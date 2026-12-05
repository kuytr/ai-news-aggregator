"""
services/summarizer_service.py - AI Summarization Service

Uses the OpenAI API to generate concise 3-5 line summaries of news articles.
Falls back to a simple extractive summary if OpenAI is unavailable.

The model name can be changed WITHOUT editing code: add an environment
variable OPENAI_MODEL on Render (e.g. OPENAI_MODEL=gpt-5.6-terra).
"""

import logging
import os
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)

# gpt-3.5-turbo was shut down by OpenAI (Oct 2026). This is the replacement
# OpenAI recommends for it. Override with the OPENAI_MODEL environment variable.
DEFAULT_MODEL = "gpt-5.6-terra"

# Set to True after a permanent error (bad key, unknown model, no quota) so we
# stop calling OpenAI for every article - that was making fetches slow.
_openai_disabled = False


def _model_name() -> str:
    return (os.getenv("OPENAI_MODEL") or DEFAULT_MODEL).strip()


def _disable(reason: str) -> None:
    global _openai_disabled
    _openai_disabled = True
    logger.warning(
        "OpenAI summaries switched off until the server restarts (%s). "
        "Using simple fallback summaries instead.",
        reason,
    )


def summarize_article(title: str, content: str) -> Optional[str]:
    """
    Generate a concise AI summary of an article using OpenAI.
    Falls back to an extractive summary if OpenAI is unavailable.
    """
    if _openai_disabled:
        return _fallback_summary(content or title)

    if not settings.openai_api_key:
        logger.warning("OpenAI API key not configured. Skipping summarization.")
        return _fallback_summary(content or title)

    if not content or len(content.strip()) < 100:
        return _fallback_summary(content or title)

    try:
        from openai import OpenAI

        client = OpenAI(api_key=settings.openai_api_key)
        model = _model_name()

        prompt = f"""Summarize the following news article in exactly 3-5 concise sentences.
Focus on the key facts, who is involved, and the significance.
Do not use bullet points. Write in plain English.

Title: {title}

Content: {content[:4000]}

Summary:"""

        messages = [
            {
                "role": "system",
                "content": "You are a professional news editor who creates concise, factual article summaries.",
            },
            {"role": "user", "content": prompt},
        ]

        try:
            # Current OpenAI models use max_completion_tokens.
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                max_completion_tokens=600,
            )
        except Exception as first_error:
            # Very old models only know max_tokens - retry once with that.
            if "max_completion_tokens" in str(first_error):
                response = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    max_tokens=200,
                )
            else:
                raise

        summary = (response.choices[0].message.content or "").strip()
        if not summary:
            return _fallback_summary(content or title)

        logger.debug("Summary generated for: %s", title[:50])
        return summary

    except Exception as e:
        error_str = str(e)

        if "insufficient_quota" in error_str or "429" in error_str:
            _disable("quota or rate limit reached")
        elif "invalid_api_key" in error_str or "401" in error_str:
            _disable("API key rejected")
        elif "model_not_found" in error_str or "404" in error_str or "deprecated" in error_str:
            _disable(f"model '{_model_name()}' is not available - set OPENAI_MODEL")
        else:
            logger.error("OpenAI summarization failed: %s", e)

        return _fallback_summary(content or title)


def _fallback_summary(content: str, max_chars: int = 400) -> str:
    """
    Simple fallback: return the first paragraph as summary.
    Used when the OpenAI API is unavailable.
    """
    if not content:
        return ""
    truncated = content[:max_chars]
    last_period = truncated.rfind(".")
    if last_period > 100:
        return truncated[:last_period + 1]
    return truncated + "..."