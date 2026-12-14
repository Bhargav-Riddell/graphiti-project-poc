"""Verify Neo4j Aura and the configured standard OpenAI models without writes."""

from __future__ import annotations

from dataclasses import dataclass

from neo4j import GraphDatabase
from neo4j.exceptions import AuthError, Neo4jError, ServiceUnavailable
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    NotFoundError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)

from src.config import ConfigurationError, Settings, load_settings


@dataclass(frozen=True)
class CheckResult:
    success: bool
    message: str


def _classify_openai_failure(exc: Exception, purpose: str) -> str:
    if isinstance(exc, AuthenticationError):
        return "Invalid OpenAI API key."
    if isinstance(exc, RateLimitError):
        error_code = getattr(exc, "code", None)
        if error_code in {"insufficient_quota", "billing_hard_limit_reached"}:
            return "OpenAI billing or quota failure."
        return "OpenAI rate limit reached."
    if isinstance(exc, (APITimeoutError, APIConnectionError)):
        return "OpenAI network timeout or connection failure."
    if isinstance(exc, NotFoundError):
        return f"The configured {purpose} model is unavailable."
    if isinstance(exc, OpenAIError):
        status_code = getattr(exc, "status_code", None)
        if status_code == 403:
            return f"The configured {purpose} model is unavailable or not permitted."
        return f"OpenAI {purpose} request failed ({type(exc).__name__})."
    return f"OpenAI {purpose} request failed ({type(exc).__name__})."


def _check_neo4j(settings: Settings) -> CheckResult:
    driver = None
    try:
        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )
        driver.verify_connectivity()
        with driver.session() as session:
            record = session.run("RETURN 1 AS connection_check").single()
            if record is None or record["connection_check"] != 1:
                return CheckResult(False, "Neo4j Aura returned an unexpected response.")
        return CheckResult(True, "Read-only connection succeeded.")
    except AuthError:
        return CheckResult(False, "Invalid Neo4j Aura credentials.")
    except ServiceUnavailable:
        return CheckResult(False, "Neo4j Aura is unavailable or unreachable.")
    except ValueError:
        return CheckResult(False, "Invalid Neo4j Aura URI.")
    except Neo4jError as exc:
        return CheckResult(False, f"Neo4j connection failed ({type(exc).__name__}).")
    except Exception as exc:
        return CheckResult(False, f"Neo4j connection failed ({type(exc).__name__}).")
    finally:
        if driver is not None:
            driver.close()


def _check_openai_chat(client: OpenAI, model: str) -> CheckResult:
    try:
        client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with OK."}],
            max_tokens=5,
        )
        return CheckResult(True, "Small chat request succeeded.")
    except Exception as exc:
        return CheckResult(False, _classify_openai_failure(exc, "chat"))


def _check_openai_embedding(client: OpenAI, model: str) -> CheckResult:
    try:
        client.embeddings.create(model=model, input="connection check")
        return CheckResult(True, "Small embedding request succeeded.")
    except Exception as exc:
        return CheckResult(False, _classify_openai_failure(exc, "embedding"))


def _print_result(name: str, result: CheckResult) -> bool:
    status = "SUCCESS" if result.success else "FAILED"
    print(f"{name}: {status} - {result.message}")
    return result.success


def main() -> int:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        _print_result("Configuration", CheckResult(False, str(exc)))
        return 1
    _print_result("Configuration", CheckResult(True, "Required settings are present."))

    neo4j_result = _check_neo4j(settings)
    all_successful = _print_result("Neo4j Aura", neo4j_result)

    openai_client = OpenAI(api_key=settings.openai_api_key)
    try:
        print(f"OpenAI chat model: {settings.openai_chat_model}")
        chat_result = _check_openai_chat(openai_client, settings.openai_chat_model)
        all_successful = _print_result("OpenAI chat model", chat_result) and all_successful

        print(f"OpenAI embedding model: {settings.openai_embedding_model}")
        embedding_result = _check_openai_embedding(
            openai_client, settings.openai_embedding_model
        )
        all_successful = (
            _print_result("OpenAI embedding model", embedding_result) and all_successful
        )
    finally:
        openai_client.close()

    return 0 if all_successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
