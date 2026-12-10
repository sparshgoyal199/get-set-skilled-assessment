import asyncio
import logging
import os
from typing import Awaitable, Callable, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)
T = TypeVar("T")


def get_active_provider() -> str | None:
    """Return 'gemini', 'openai', or None if no API key is configured."""
    if os.getenv("GEMINI_API_KEY", "").strip():
        return "gemini"
    if os.getenv("OPENAI_API_KEY", "").strip():
        return "openai"
    return None


def _build_chat_model():
    """Instantiate the configured LangChain chat model only when a key exists."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=gemini_key,
            temperature=0.0,
        )

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        model_name = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
        return ChatOpenAI(
            model=model_name,
            api_key=openai_key,
            temperature=0.0,
        )

    return None


async def call_llm_structured(
    system_prompt: str,
    user_prompt: str,
    schema: type[SchemaT],
    timeout: float = 25.0,
) -> SchemaT | None:
    """
    Invoke the configured LLM with Pydantic structured output.
    Returns None if no key is set or if the call/validation fails (triggering rule fallback).
    """
    model = _build_chat_model()
    if model is None:
        return None

    try:
        structured_llm = model.with_structured_output(schema)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]
        result = await asyncio.wait_for(structured_llm.ainvoke(messages), timeout=timeout)
        return result
    except Exception as exc:
        logger.warning("Structured LLM call failed, falling back to rules: %s", exc)
        return None


async def run_with_concurrency(
    tasks: list[Callable[[], Awaitable[T]]],
    max_concurrent: int = 3,
) -> list[T]:
    """Run async batch LLM calls safely without triggering provider rate limits."""
    semaphore = asyncio.Semaphore(max_concurrent)

    async def _bounded(fn: Callable[[], Awaitable[T]]) -> T:
        async with semaphore:
            return await fn()

    return await asyncio.gather(*(_bounded(t) for t in tasks))