"""Dry-run validation and chronological ingestion of Word meeting transcripts."""

from __future__ import annotations

import argparse
import asyncio
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from docx import Document
from docx.document import Document as DocumentType
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from docx.text.paragraph import Paragraph

from src.config import (
    PROJECT_ROOT,
    ConfigurationError,
    ProjectIdentity,
    load_project_identity,
    load_settings,
)
from src.graphiti_client import close_graphiti, create_graphiti

if TYPE_CHECKING:
    from graphiti_core import Graphiti

TRANSCRIPTS_DIR = PROJECT_ROOT / "transcripts"
_FILENAME_PATTERN = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})_(?P<name>[A-Za-z0-9][A-Za-z0-9_-]*)$"
)


@dataclass(frozen=True)
class TranscriptFilename:
    path: Path
    meeting_date: datetime
    episode_name: str
    source_id: str


@dataclass(frozen=True)
class TranscriptExtractionResult:
    text: str
    paragraph_count: int
    table_count: int
    extracted_character_count: int


class TranscriptError(ValueError):
    """A safe, user-facing transcript validation or extraction failure."""


@dataclass(frozen=True)
class PreparedTranscript:
    filename: TranscriptFilename
    extraction: TranscriptExtractionResult


def parse_transcript_filename(
    path: Path, identity: ProjectIdentity
) -> TranscriptFilename:
    if path.name.startswith("~$"):
        raise TranscriptError("Temporary Microsoft Word files are ignored.")
    if path.suffix.lower() != ".docx":
        raise TranscriptError("Transcript files must use the .docx extension.")

    match = _FILENAME_PATTERN.fullmatch(path.stem)
    if match is None:
        raise TranscriptError(
            "Filename must follow YYYY-MM-DD_short-meeting-name.docx."
        )
    try:
        meeting_day = date.fromisoformat(match.group("date"))
    except ValueError as exc:
        raise TranscriptError("Filename contains an invalid calendar date.") from exc

    source_id = uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"{identity.project_id}\n{identity.graphiti_group_id}\n{path.name}",
    )
    return TranscriptFilename(
        path=path,
        meeting_date=datetime.combine(meeting_day, time.min, tzinfo=timezone.utc),
        episode_name=path.stem,
        source_id=str(source_id),
    )


def extract_transcript(path: Path) -> TranscriptExtractionResult:
    """Extract paragraph and table text in document order without editing it."""
    if path.name.startswith("~$"):
        raise TranscriptError("Temporary Microsoft Word files are ignored.")
    if path.suffix.lower() != ".docx":
        raise TranscriptError("Transcript files must use the .docx extension.")
    if not path.is_file():
        raise TranscriptError(f"Transcript file not found: {path.name}")

    try:
        document: DocumentType = Document(str(path))
    except (PackageNotFoundError, OSError, ValueError) as exc:
        raise TranscriptError(
            "Could not read the Word document; it may be corrupted, encrypted, "
            "or an unsupported document."
        ) from exc
    except Exception as exc:
        raise TranscriptError(
            "Could not read the Word document; it may be corrupted, encrypted, "
            "or an unsupported document."
        ) from exc

    blocks: list[str] = []
    paragraph_count = 0
    table_count = 0
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            value = item.text.strip()
            if value:
                blocks.append(value)
                paragraph_count += 1
        elif isinstance(item, Table):
            table_count += 1
            seen_cells: set[int] = set()
            for row in item.rows:
                for cell in row.cells:
                    cell_identity = id(cell._tc)
                    if cell_identity in seen_cells:
                        continue
                    seen_cells.add(cell_identity)
                    value = cell.text.strip()
                    if value:
                        blocks.append(value)

    text = "\n".join(blocks).strip()
    if not text:
        raise TranscriptError("No readable paragraph or table text was found.")

    return TranscriptExtractionResult(
        text=text,
        paragraph_count=paragraph_count,
        table_count=table_count,
        extracted_character_count=len(text),
    )


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate or ingest Word meeting transcripts into Graphiti."
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--file",
        type=Path,
        help="Path to one .docx transcript.",
    )
    selection.add_argument(
        "--all",
        action="store_true",
        help="Process all .docx transcripts under transcripts/ in date order.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and report safe extraction statistics without connecting.",
    )
    return parser.parse_args()


def _candidate_paths(
    args: argparse.Namespace, identity: ProjectIdentity
) -> list[Path]:
    if args.file is not None:
        return [args.file]
    return sorted(
        (
            path
            for path in TRANSCRIPTS_DIR.rglob("*")
            if path.is_file()
            and path.suffix.lower() == ".docx"
            and not path.name.startswith("~$")
        ),
        key=lambda path: _chronological_sort_key(path, identity),
    )


def _chronological_sort_key(
    path: Path, identity: ProjectIdentity
) -> tuple[datetime, str]:
    try:
        metadata = parse_transcript_filename(path, identity)
        return (metadata.meeting_date, path.name.casefold())
    except TranscriptError:
        return (datetime.max.replace(tzinfo=timezone.utc), path.name.casefold())


def _prepare(path: Path, identity: ProjectIdentity) -> PreparedTranscript:
    filename = parse_transcript_filename(path, identity)
    extraction = extract_transcript(path)
    return PreparedTranscript(filename=filename, extraction=extraction)


def _report_dry_run(paths: list[Path], identity: ProjectIdentity) -> int:
    valid_count = 0
    invalid_count = 0
    for path in paths:
        try:
            prepared = _prepare(path, identity)
        except TranscriptError as exc:
            invalid_count += 1
            print(f"INVALID {path.name}: {exc}")
            continue
        valid_count += 1
        print(
            "VALID "
            f"{path.name} | "
            f"date={prepared.filename.meeting_date.date().isoformat()} | "
            f"paragraphs={prepared.extraction.paragraph_count} | "
            f"tables={prepared.extraction.table_count} | "
            f"characters={prepared.extraction.extracted_character_count}"
        )
    print(f"Dry run complete: valid={valid_count}, invalid_or_unreadable={invalid_count}.")
    return 1 if invalid_count else 0


def _safe_exception_summary(exc: Exception) -> str:
    # Exception messages from remote clients can contain request details or secrets.
    return f"{type(exc).__name__}; check the installed dependencies and configuration."


async def _ingest(paths: list[Path], identity: ProjectIdentity) -> int:
    prepared_items: list[PreparedTranscript] = []
    failed = 0
    for path in paths:
        try:
            prepared_items.append(_prepare(path, identity))
        except TranscriptError as exc:
            failed += 1
            print(f"FAILED {path.name}: {exc}")

    skipped_duplicates = 0

    if not prepared_items:
        print(
            f"Ingestion complete: successfully_ingested=0, "
            f"skipped_duplicates={skipped_duplicates}, failed_files={failed}."
        )
        return 1 if failed else 0

    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(f"CONFIGURATION ERROR: {exc}")
        print(
            f"Ingestion complete: successfully_ingested=0, "
            f"skipped_duplicates={skipped_duplicates}, "
            f"failed_files={failed + len(prepared_items)}."
        )
        return 1

    graphiti: Graphiti | None = None
    graphiti_client: Graphiti
    ingested = 0
    try:
        graphiti_client = create_graphiti(settings)
        graphiti = graphiti_client
        from graphiti_core.errors import NodeNotFoundError
        from graphiti_core.nodes import EpisodeType, EpisodicNode

    except Exception as exc:
        failed += len(prepared_items)
        print(
            "FAILED to initialize Graphiti client: "
            f"{_safe_exception_summary(exc)}"
        )
    else:
        graph_candidates: list[PreparedTranscript] = []
        for item in prepared_items:
            try:
                await EpisodicNode.get_by_uuid(
                    graphiti_client.driver,
                    item.filename.source_id,
                    group_id=settings.graphiti_group_id,
                )
            except NodeNotFoundError:
                graph_candidates.append(item)
            except Exception as exc:
                failed += 1
                print(
                    f"FAILED duplicate check for {item.filename.path.name}: "
                    f"{_safe_exception_summary(exc)}"
                )
            else:
                skipped_duplicates += 1
                print(
                    f"SKIPPED existing Graphiti episode: {item.filename.path.name}"
                )

        if graph_candidates:
            try:
                await graphiti_client.build_indices_and_constraints()
            except Exception as exc:
                failed += len(graph_candidates)
                graph_candidates = []
                print(
                    "FAILED to initialize Graphiti indexes and constraints: "
                    f"{_safe_exception_summary(exc)}"
                )

        for item in graph_candidates:
            try:
                await graphiti_client.add_episode(
                    name=item.filename.episode_name,
                    episode_body=item.extraction.text,
                    source=EpisodeType.text,
                    source_description=f"Word transcript: {item.filename.path.name}",
                    reference_time=item.filename.meeting_date,
                    group_id=settings.graphiti_group_id,
                    uuid=item.filename.source_id,
                )
                ingested += 1
                print(f"INGESTED {item.filename.path.name}")
            except Exception as exc:
                failed += 1
                print(
                    f"FAILED {item.filename.path.name}: "
                    f"{_safe_exception_summary(exc)}"
                )
    finally:
        if graphiti is not None:
            try:
                await close_graphiti(graphiti)
            except Exception as exc:
                failed += 1
                print(f"WARNING: Graphiti cleanup failed: {_safe_exception_summary(exc)}")

    print(
        f"Ingestion complete: successfully_ingested={ingested}, "
        f"skipped_duplicates={skipped_duplicates}, failed_files={failed}."
    )
    return 1 if failed else 0


def main() -> int:
    args = _arguments()
    try:
        identity = load_project_identity()
    except ConfigurationError as exc:
        print(f"CONFIGURATION ERROR: {exc}")
        return 1
    paths = _candidate_paths(args, identity)
    if not paths:
        print("No .docx transcript files were found.")
        return 0
    if args.dry_run:
        return _report_dry_run(paths, identity)
    try:
        return asyncio.run(_ingest(paths, identity))
    except RuntimeError as exc:
        print(f"INGESTION ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
