"""Marvin AI helpers — init + safe wrappers for extract/cast/fn."""
import os
import logging
from typing import Any, Type, TypeVar, Optional
from functools import wraps

logger = logging.getLogger(__name__)
T = TypeVar("T")

_marvin_initialized = False


def init_marvin_model():
    """Ustaw model Marvin na gemini-2.5-flash z lokalnego gateway.
    Bezpieczne do wielokrotnego wywołania (idempotent).
    """
    global _marvin_initialized
    if _marvin_initialized:
        return

    from marvin.settings import settings
    model = os.getenv("MARVIN_MODEL", "gemini-2.5-flash")
    settings.openai.chat.completions.model = model
    logger.info(f"Marvin model → {model}, base_url → {settings.openai.base_url}")
    _marvin_initialized = True


def marvin_extract_safe(
    text: str,
    target: Type[T] = str,
    instructions: str = "",
    max_retries: int = 2,
) -> list[T]:
    """Safe wrapper na marvin.extract() z retry i fallback."""
    init_marvin_model()
    import marvin
    for attempt in range(max_retries + 1):
        try:
            return marvin.extract(text, target=target, instructions=instructions)
        except Exception as e:
            logger.warning(f"marvin.extract attempt {attempt+1}/{max_retries+1} failed: {e}")
            if attempt == max_retries:
                logger.error(f"marvin.extract failed after {max_retries+1} attempts")
                return []


def marvin_cast_safe(
    text: str,
    target: Type[T],
    instructions: str = "",
    max_retries: int = 2,
) -> Optional[T]:
    """Safe wrapper na marvin.cast() z retry."""
    init_marvin_model()
    import marvin
    for attempt in range(max_retries + 1):
        try:
            return marvin.cast(text, target=target, instructions=instructions)
        except Exception as e:
            logger.warning(f"marvin.cast attempt {attempt+1}/{max_retries+1} failed: {e}")
            if attempt == max_retries:
                logger.error(f"marvin.cast failed after {max_retries+1} attempts")
                return None


def marvin_fn_safe(fn, *args, max_retries: int = 2, **kwargs) -> Any:
    """Safe wrapper na marvin.fn decorated functions."""
    init_marvin_model()
    for attempt in range(max_retries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            logger.warning(f"marvin.fn attempt {attempt+1}/{max_retries+1} failed: {e}")
            if attempt == max_retries:
                logger.error(f"marvin.fn failed after {max_retries+1} attempts")
                return None
