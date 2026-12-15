"""Process-wide LLM client.

Provider clients hold HTTP connection pools and API configuration, so the API
builds exactly one per process instead of one per request.
"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.llm.base import LLMClient
from app.llm.factory import build_llm_client_with_fallback


@lru_cache(maxsize=1)
def get_llm_client() -> LLMClient:
    return build_llm_client_with_fallback(get_settings())


def reset_llm_client() -> None:
    """Drop the cached client (used by tests that change provider settings)."""
    get_llm_client.cache_clear()
