"""Graphiti semantic search restricted to the configured project group."""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

from src.config import ConfigurationError, load_settings
from src.graphiti_client import close_graphiti, create_graphiti


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search project knowledge with Graphiti semantic/hybrid search."
    )
    parser.add_argument("query", help="Natural-language question to search.")
    parser.add_argument("--limit", type=int, default=5, help="Maximum result count.")
    return parser.parse_args()


def _display_value(label: str, value: Any) -> None:
    if value is None:
        return
    rendered = str(value).replace("\r", " ").replace("\n", " ")
    if len(rendered) > 500:
        rendered = rendered[:500] + "..."
    print(f"  {label}: {rendered}")


def _display_edges(edges: list[Any], scores: list[float]) -> None:
    for index, edge in enumerate(edges):
        print(f"Fact result {index + 1}:")
        for label, attribute in (
            ("Fact", "fact"),
            ("Relationship", "name"),
            ("Relationship UUID", "uuid"),
            ("Source entity UUID", "source_node_uuid"),
            ("Target entity UUID", "target_node_uuid"),
            ("Source episode UUID(s)", "episodes"),
            ("Created time", "created_at"),
            ("Valid from", "valid_at"),
            ("Valid to / invalid from", "invalid_at"),
            ("Expired time", "expired_at"),
            ("Episode reference time", "reference_time"),
        ):
            _display_value(label, getattr(edge, attribute, None))
        if index < len(scores):
            _display_value("Search ordering score", scores[index])


async def _search(query: str, limit: int) -> int:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"CONFIGURATION ERROR: {exc}")
        return 1

    graphiti: Any | None = None
    try:
        graphiti = create_graphiti(settings)
        from graphiti_core.search.search_config_recipes import (
            EDGE_HYBRID_SEARCH_RRF,
        )

        search_config = EDGE_HYBRID_SEARCH_RRF.model_copy(update={"limit": limit})
        results = await graphiti.search_(
            query=query,
            config=search_config,
            group_ids=[settings.graphiti_group_id],
        )
        if not results.edges:
            print("No matching project knowledge was found.")
            return 0
        _display_edges(results.edges, results.edge_reranker_scores)
        return 0
    except Exception as exc:
        print(
            "Graphiti search failed "
            f"({type(exc).__name__}); check connectivity and installed dependencies."
        )
        return 1
    finally:
        if graphiti is not None:
            try:
                await close_graphiti(graphiti)
            except Exception as exc:
                print(f"WARNING: Graphiti cleanup failed ({type(exc).__name__}).")


def main() -> int:
    args = _arguments()
    if args.limit < 1:
        print("ERROR: --limit must be a positive integer.")
        return 2
    return asyncio.run(_search(args.query, args.limit))


if __name__ == "__main__":
    raise SystemExit(main())
