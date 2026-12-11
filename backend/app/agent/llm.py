"""LLM provider, swappable from .env (LLM_PROVIDER / LLM_MODEL)."""

import os
from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from app.config import get_settings


@lru_cache
def get_chat_model() -> BaseChatModel:
    settings = get_settings()
    if settings.groq_api_key and not os.environ.get("GROQ_API_KEY"):
        os.environ["GROQ_API_KEY"] = settings.groq_api_key.get_secret_value()
    return init_chat_model(
        model=settings.llm_model,
        model_provider=settings.llm_provider,
        temperature=0,
        max_retries=2,
        timeout=20,
    )
