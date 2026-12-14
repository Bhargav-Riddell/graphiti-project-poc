# Graphiti project-management POC

This local Python POC ingests chronological Word meeting transcripts, stores
Graphiti-extracted knowledge in Neo4j Aura, supports read-only graph inspection,
and searches project knowledge with Graphiti's semantic/hybrid search.

## Architecture

```text
Word transcripts -> Graphiti -> OpenAI
                         |
                         v
                     Neo4j Aura
```

The local app extracts Word paragraphs and table text. Graphiti uses OpenAI
models to extract and search knowledge, and stores the resulting graph in
Neo4j Aura.

## Project files

```text
graphiti-project-poc/
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── requirements-lock.txt
├── transcripts/
│   └── README.md
└── src/
    ├── __init__.py
    ├── config.py
    ├── graphiti_client.py
    ├── ingest_transcripts.py
    ├── inspect_graph.py
    ├── search_graph.py
    └── verify_connections.py
```

## Python modules

- `src/__init__.py` marks `src` as the application package.
- `src/config.py` loads and validates environment settings.
- `src/graphiti_client.py` configures Graphiti, OpenAI models, and resource cleanup.
- `src/ingest_transcripts.py` validates, extracts, dry-runs, and ingests Word files.
- `src/inspect_graph.py` runs read-only graph summaries and record inspection.
- `src/search_graph.py` performs group-filtered Graphiti semantic/hybrid search.
- `src/verify_connections.py` checks configured OpenAI models and Neo4j connectivity.

## Setup

Requires Python 3.10+, an OpenAI API key, and a Neo4j Aura database. API
usage and billing are separate from a ChatGPT subscription.

In PowerShell, from the parent directory:

```powershell
cd .\graphiti-project-poc
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set the values in `.env` before using commands that connect to OpenAI or Neo4j:

```dotenv
OPENAI_API_KEY=
OPENAI_CHAT_MODEL=gpt-4.1-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
NEO4J_URI=neo4j+s://your-instance-id.databases.neo4j.io
NEO4J_USER=neo4j
NEO4J_PASSWORD=
PROJECT_ID=project-management-poc
GRAPHITI_GROUP_ID=project-management-poc
GRAPHITI_TELEMETRY_ENABLED=false
SEMAPHORE_LIMIT=5
```

Never commit `.env` or put credentials in source code.

## Transcripts

Place `.docx` files under `transcripts/`, named
`YYYY-MM-DD_short-meeting-name.docx`. The date becomes the episode reference
time. The reader extracts body paragraphs and table text in document order;
documents are not modified. Word temporary files beginning with `~$` are
ignored. See [transcripts/README.md](./transcripts/README.md) for extraction
limitations.

Validate files without credentials or network connections:

```powershell
python -m src.ingest_transcripts --all --dry-run
```

Ingest one transcript or all transcripts chronologically:

```powershell
python -m src.ingest_transcripts --file .\transcripts\2026-11-17_project-status-meeting.docx
python -m src.ingest_transcripts --all
```

Ingestion checks deterministic episode UUIDs in the configured Graphiti group
and skips existing episodes.

## Commands

Verify configuration and connectivity. This sends small OpenAI requests and
performs a read-only Neo4j connection check:

```powershell
python -m src.verify_connections
```

Inspect the graph with read-only Neo4j queries:

```powershell
python -m src.inspect_graph --summary
python -m src.inspect_graph --schema
python -m src.inspect_graph --entities --limit 10
python -m src.inspect_graph --relationships --limit 10
python -m src.inspect_graph --episodes --limit 10
```

Search knowledge in the configured Graphiti group:

```powershell
python -m src.search_graph "What is blocking the integration?"
python -m src.search_graph "Who owns the integration work?" --limit 5
```

## Implementation notes

- The project pins `graphiti-core==0.32.1`; search uses its hybrid recipe and
  filters by `GRAPHITI_GROUP_ID`. Embeddings use 1536 dimensions.
- Inspection reports source and temporal fields without displaying complete
  episode bodies. Ingestion sends transcript content to configured external
  services; follow your organization's data-handling requirements.

