"""Application settings loaded on demand, so transcript checks need no secrets."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"

_DEFAULTS = {
    "OPENAI_CHAT_MODEL": "gpt-4.1-mini",
    "OPENAI_EMBEDDING_MODEL": "text-embedding-3-small",
    "PROJECT_ID": "project-management-poc",
    "GRAPHITI_GROUP_ID": "project-management-poc",
    "GRAPHITI_TELEMETRY_ENABLED": "false",
    "SEMAPHORE_LIMIT": "5",
}
_NEO4J_SCHEMES = ("neo4j://", "neo4j+s://", "bolt://", "bolt+s://")


@dataclass(frozen=True)
class Settings:
    openai_api_key: str
    openai_chat_model: str
    openai_embedding_model: str
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    project_id: str
    graphiti_group_id: str
    graphiti_telemetry_enabled: bool
    semaphore_limit: int


@dataclass(frozen=True)
class ProjectIdentity:
    project_id: str
    graphiti_group_id: str


class ConfigurationError(ValueError):
    """A safe, user-facing application configuration problem."""


def _env_value(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _project_identity() -> ProjectIdentity:
    project_id = _env_value("PROJECT_ID", _DEFAULTS["PROJECT_ID"])
    graphiti_group_id = _env_value(
        "GRAPHITI_GROUP_ID", _DEFAULTS["GRAPHITI_GROUP_ID"]
    )
    if not project_id or not graphiti_group_id:
        raise ConfigurationError("PROJECT_ID and GRAPHITI_GROUP_ID must not be empty.")
    return ProjectIdentity(project_id=project_id, graphiti_group_id=graphiti_group_id)


def load_project_identity() -> ProjectIdentity:
    """Load non-secret project identifiers without requiring connection secrets."""
    load_dotenv(dotenv_path=ENV_FILE, override=False)
    return _project_identity()


def load_settings() -> Settings:
    """Load and validate all settings; error messages never include secret values."""
    load_dotenv(dotenv_path=ENV_FILE, override=False)

    required = {
        "OPENAI_API_KEY": _env_value("OPENAI_API_KEY"),
        "NEO4J_URI": _env_value("NEO4J_URI"),
        "NEO4J_USER": _env_value("NEO4J_USER"),
        "NEO4J_PASSWORD": _env_value("NEO4J_PASSWORD"),
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ConfigurationError(
            "Missing required configuration: " + ", ".join(missing)
        )

    neo4j_uri = required["NEO4J_URI"]
    if not neo4j_uri.startswith(_NEO4J_SCHEMES):
        raise ConfigurationError(
            "NEO4J_URI must begin with neo4j://, neo4j+s://, bolt://, or bolt+s://."
        )

    semaphore_value = _env_value("SEMAPHORE_LIMIT", _DEFAULTS["SEMAPHORE_LIMIT"])
    try:
        semaphore_limit = int(semaphore_value)
    except ValueError as exc:
        raise ConfigurationError("SEMAPHORE_LIMIT must be a positive integer.") from exc
    if semaphore_limit < 1:
        raise ConfigurationError("SEMAPHORE_LIMIT must be a positive integer.")

    telemetry_value = _env_value(
        "GRAPHITI_TELEMETRY_ENABLED", _DEFAULTS["GRAPHITI_TELEMETRY_ENABLED"]
    ).lower()
    if telemetry_value not in {"true", "false"}:
        raise ConfigurationError(
            "GRAPHITI_TELEMETRY_ENABLED must be either true or false."
        )

    identity = _project_identity()

    return Settings(
        openai_api_key=required["OPENAI_API_KEY"],
        openai_chat_model=_env_value(
            "OPENAI_CHAT_MODEL", _DEFAULTS["OPENAI_CHAT_MODEL"]
        ),
        openai_embedding_model=_env_value(
            "OPENAI_EMBEDDING_MODEL", _DEFAULTS["OPENAI_EMBEDDING_MODEL"]
        ),
        neo4j_uri=neo4j_uri,
        neo4j_user=required["NEO4J_USER"],
        neo4j_password=required["NEO4J_PASSWORD"],
        project_id=identity.project_id,
        graphiti_group_id=identity.graphiti_group_id,
        graphiti_telemetry_enabled=telemetry_value == "true",
        semaphore_limit=semaphore_limit,
    )
