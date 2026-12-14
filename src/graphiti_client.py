"""Centralized Graphiti and standard OpenAI client construction."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from src.config import Settings

if TYPE_CHECKING:
    from graphiti_core import Graphiti

EMBEDDING_DIMENSION = 1536


def create_graphiti(settings: Settings) -> Graphiti:
    """Create Graphiti configured for standard OpenAI and Neo4j Aura."""
    os.environ["GRAPHITI_TELEMETRY_ENABLED"] = str(
        settings.graphiti_telemetry_enabled
    ).lower()
    os.environ["OPENAI_API_KEY"] = settings.openai_api_key
    os.environ["SEMAPHORE_LIMIT"] = str(settings.semaphore_limit)
    # Graphiti reads this once at import time to size generated/query embedding vectors.
    os.environ["EMBEDDING_DIM"] = str(EMBEDDING_DIMENSION)

    from graphiti_core import Graphiti
    from graphiti_core.cross_encoder.openai_reranker_client import OpenAIRerankerClient
    from graphiti_core.embedder import OpenAIEmbedder, OpenAIEmbedderConfig
    from graphiti_core.llm_client import LLMConfig, OpenAIClient

    llm_client = OpenAIClient(
        config=LLMConfig(
            api_key=settings.openai_api_key,
            model=settings.openai_chat_model,
            small_model=settings.openai_chat_model,
        )
    )
    embedder = OpenAIEmbedder(
        config=OpenAIEmbedderConfig(
            api_key=settings.openai_api_key,
            embedding_model=settings.openai_embedding_model,
            embedding_dim=EMBEDDING_DIMENSION,
        )
    )
    cross_encoder = OpenAIRerankerClient(
        config=LLMConfig(
            api_key=settings.openai_api_key,
            model=settings.openai_chat_model,
            small_model=settings.openai_chat_model,
        )
    )
    return Graphiti(
        settings.neo4j_uri,
        settings.neo4j_user,
        settings.neo4j_password,
        llm_client=llm_client,
        embedder=embedder,
        cross_encoder=cross_encoder,
        max_coroutines=settings.semaphore_limit,
    )


async def close_graphiti(graphiti: Graphiti) -> None:
    """Close Graphiti's database driver and its owned async OpenAI clients."""
    failures: list[Exception] = []
    try:
        await graphiti.close()
    except Exception as exc:
        failures.append(exc)

    clients = (
        getattr(getattr(graphiti, "llm_client", None), "client", None),
        getattr(getattr(graphiti, "embedder", None), "client", None),
        getattr(getattr(graphiti, "cross_encoder", None), "client", None),
    )
    closed: set[int] = set()
    for client in clients:
        if client is None or id(client) in closed:
            continue
        closed.add(id(client))
        try:
            await client.close()
        except Exception as exc:
            failures.append(exc)

    if failures:
        raise RuntimeError("Failed to close one or more Graphiti resources.") from failures[0]
