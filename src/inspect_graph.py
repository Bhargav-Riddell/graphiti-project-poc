"""Read-only inspection of the Graphiti graph stored in Neo4j Aura."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from typing import Any

from neo4j import Driver, GraphDatabase
from neo4j.exceptions import AuthError, Neo4jError, ServiceUnavailable

from src.config import ConfigurationError, load_settings

_SAFE_NODE_FIELDS = (
    "uuid",
    "name",
    "fact",
    "group_id",
    "created_at",
    "valid_at",
    "invalid_at",
    "expired_at",
    "reference_time",
    "episodes",
    "entity_edges",
    "first_episode_uuid",
    "last_episode_uuid",
    "source",
    "source_description",
)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect Graphiti's Neo4j schema and stored graph records."
    )
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--summary", action="store_true")
    modes.add_argument("--schema", action="store_true")
    modes.add_argument("--entities", action="store_true")
    modes.add_argument("--relationships", action="store_true")
    modes.add_argument("--episodes", action="store_true")
    parser.add_argument("--limit", type=int, default=10, help="Maximum sample size.")
    return parser.parse_args()


def _safe_value(value: Any, max_length: int = 240) -> str:
    if value is None:
        return ""
    rendered = str(value).replace("\r", " ").replace("\n", " ")
    if len(rendered) > max_length:
        return rendered[:max_length] + "..."
    return rendered


def _print_safe_fields(record: Mapping[str, Any]) -> None:
    for key in _SAFE_NODE_FIELDS:
        value = record.get(key)
        if value is not None:
            print(f"  {key}: {_safe_value(value)}")


def _run_summary(driver: Driver) -> None:
    with driver.session() as session:
        node_count = session.run("MATCH (n) RETURN count(n) AS count").single()["count"]
        relationship_count = session.run(
            "MATCH ()-[r]->() RETURN count(r) AS count"
        ).single()["count"]
        print(f"Total nodes: {node_count}")
        print(f"Total relationships: {relationship_count}")

        print("Node counts by actual label:")
        records = session.run(
            "MATCH (n) UNWIND labels(n) AS label "
            "RETURN label, count(*) AS count ORDER BY count DESC, label"
        )
        for record in records:
            print(f"  {record['label']}: {record['count']}")

        print("Relationship counts by actual type:")
        records = session.run(
            "MATCH ()-[r]->() "
            "RETURN type(r) AS relationship_type, count(*) AS count "
            "ORDER BY count DESC, relationship_type"
        )
        for record in records:
            print(f"  {record['relationship_type']}: {record['count']}")


def _run_schema(driver: Driver) -> None:
    all_property_names: set[str] = set()
    with driver.session() as session:
        # Node/relationship property queries reflect Graphiti 0.32.1's stored schema.
        print("Actual node labels and property names:")
        for record in session.run(
            "MATCH (n) UNWIND labels(n) AS label "
            "RETURN label, collect(DISTINCT keys(n)) AS property_key_sets "
            "ORDER BY label"
        ):
            keys: set[str] = set()
            for key_set in record["property_key_sets"]:
                keys.update(key_set)
            all_property_names.update(keys)
            print(f"  {record['label']}: {', '.join(sorted(keys)) or '(no properties)'}")

        print("Actual relationship types and property names:")
        for record in session.run(
            "MATCH ()-[r]->() "
            "RETURN type(r) AS relationship_type, collect(DISTINCT keys(r)) AS key_sets "
            "ORDER BY relationship_type"
        ):
            keys = set()
            for key_set in record["key_sets"]:
                keys.update(key_set)
            all_property_names.update(keys)
            print(
                f"  {record['relationship_type']}: "
                f"{', '.join(sorted(keys)) or '(no properties)'}"
            )

        temporal_names = sorted(
            name
            for name in all_property_names
            if any(
                part in name.lower()
                for part in ("time", "date", "valid", "invalid", "expired")
            )
        )
        print("Available temporal property names:")
        if temporal_names:
            for name in temporal_names:
                print(f"  {name}")
        else:
            print("  None detected.")

        source_names = sorted(
            name
            for name in all_property_names
            if any(part in name.lower() for part in ("episode", "source"))
        )
        print("Available episode/source reference property names:")
        if source_names:
            for name in source_names:
                print(f"  {name}")
        else:
            print("  None detected.")

        print("Graphiti schema visualization:")
        try:
            record = session.run("CALL db.schema.visualization()").single()
            if record is None:
                print("  The server returned no visualization record.")
            else:
                print(
                    "  The procedure is available; labels and relationship types "
                    "are listed above."
                )
        except Neo4jError as exc:
            print(
                "  Schema visualization procedure unavailable "
                f"({type(exc).__name__}); label/type inspection succeeded where shown."
            )


def _run_nodes(
    driver: Driver,
    graph_label: str,
    display_name: str,
    limit: int,
    empty_message: str,
) -> None:
    query = (
        f"MATCH (n:{graph_label}) "
        "RETURN labels(n) AS labels, "
        + ", ".join(f"n.{field} AS {field}" for field in _SAFE_NODE_FIELDS)
        + " LIMIT $limit"
    )
    with driver.session() as session:
        records = list(session.run(query, limit=limit))
    if not records:
        print(empty_message)
        return
    for index, record in enumerate(records, start=1):
        print(f"{display_name} {index} labels: {', '.join(record['labels'])}")
        _print_safe_fields(record)


def _run_entities(driver: Driver, limit: int) -> None:
    # Entity is Graphiti's generic base label in the pinned 0.32.1 schema.
    _run_nodes(
        driver,
        "Entity",
        "Entity-like node",
        limit,
        "No non-episode entity-like nodes were found.",
    )


def _run_relationships(driver: Driver, limit: int) -> None:
    # RELATES_TO facts and their provenance/temporal fields are Graphiti 0.32.1 properties.
    query = (
        "MATCH (source)-[r]->(target) "
        "RETURN source.uuid AS source_uuid, source.name AS source_name, "
        "labels(source) AS source_labels, "
        "target.uuid AS target_uuid, target.name AS target_name, "
        "labels(target) AS target_labels, type(r) AS relationship_type, "
        "r.uuid AS uuid, r.name AS name, r.fact AS fact, r.group_id AS group_id, "
        "r.created_at AS created_at, r.valid_at AS valid_at, "
        "r.invalid_at AS invalid_at, r.expired_at AS expired_at, "
        "r.reference_time AS reference_time, r.episodes AS episodes "
        "LIMIT $limit"
    )
    with driver.session() as session:
        records = list(session.run(query, limit=limit))
    if not records:
        print("No relationships were found.")
        return
    for index, record in enumerate(records, start=1):
        print(
            f"Relationship {index}: "
            f"{_safe_value(record.get('source_name'))} "
            f"[{_safe_value(record.get('source_uuid'))}; {record['source_labels']}] "
            f"-[{record['relationship_type']}]-> "
            f"{_safe_value(record.get('target_name'))} "
            f"[{_safe_value(record.get('target_uuid'))}; {record['target_labels']}]"
        )
        _print_safe_fields(record)


def _run_episodes(driver: Driver, limit: int) -> None:
    # Episodic is Graphiti's source-episode label in the pinned 0.32.1 schema.
    _run_nodes(
        driver,
        "Episodic",
        "Source episode",
        limit,
        "No source-episode nodes were identified by their actual labels.",
    )


def main() -> int:
    args = _arguments()
    if args.limit < 1:
        print("ERROR: --limit must be a positive integer.")
        return 2
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"CONFIGURATION ERROR: {exc}")
        return 1

    driver = None
    try:
        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )
        driver.verify_connectivity()
        if args.summary:
            _run_summary(driver)
        elif args.schema:
            _run_schema(driver)
        elif args.entities:
            _run_entities(driver, args.limit)
        elif args.relationships:
            _run_relationships(driver, args.limit)
        elif args.episodes:
            _run_episodes(driver, args.limit)
        return 0
    except AuthError:
        print("ERROR: Invalid Neo4j Aura credentials.")
    except ServiceUnavailable:
        print("ERROR: Neo4j Aura is unavailable or unreachable.")
    except Neo4jError as exc:
        print(f"ERROR: Neo4j inspection failed ({type(exc).__name__}).")
    except Exception as exc:
        print(f"ERROR: Graph inspection failed ({type(exc).__name__}).")
    finally:
        if driver is not None:
            driver.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
