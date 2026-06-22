"""LLM-backed requirements analysis."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Type

import httpx
from pydantic import BaseModel, TypeAdapter

from app.core.config import settings

from .schemas import AnalysisReport, SegmentationResponse

logger = logging.getLogger("textual_analysis.analyzer")
_executor = ThreadPoolExecutor(max_workers=settings.MAX_CONCURRENT_ANALYSES)
_RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_OLLAMA_CLOUD_HOSTS = {"ollama.com", "www.ollama.com"}


class LLMAnalysisError(RuntimeError):
    """Base error for LLM-backed requirements analysis failures."""


class LLMTransientError(LLMAnalysisError):
    """Provider/network failure that callers can safely retry later."""


class LLMResponseError(LLMAnalysisError):
    """Provider returned a response that could not be parsed or validated."""


def _strip_json_fences(text: str) -> str:
    content = text.strip()
    content = content.replace("/no_think", "").strip()
    content = content.replace("<think></think>", "").strip()
    if "<think>" in content and "</think>" in content:
        before, _, tail = content.partition("</think>")
        content = tail.strip()
    if content.startswith("```"):
        content = content.split("```", 2)[1].strip()
        if content.lower().startswith("json"):
            content = content[4:].strip()
    first_brace = content.find("{")
    last_brace = content.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        content = content[first_brace:last_brace + 1]
    return content


def _status_code_from_exception(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    return int(status_code) if status_code is not None else None


def _is_transient_llm_error(exc: Exception) -> bool:
    status_code = _status_code_from_exception(exc)
    if status_code in _RETRYABLE_STATUS_CODES:
        return True
    name = exc.__class__.__name__.lower()
    return "timeout" in name or "connect" in name or "network" in name


def _ollama_host() -> str:
    if not settings.OLLAMA_BASE_URL:
        raise LLMTransientError("OLLAMA_BASE_URL is not configured.")
    return settings.OLLAMA_BASE_URL.rstrip("/")


def _ollama_headers(host: str) -> dict[str, str]:
    if not _is_ollama_cloud_host(host):
        return {}
    if not settings.OLLAMA_API_KEY:
        raise LLMTransientError("OLLAMA_API_KEY is required for Ollama Cloud API.")
    return {"Authorization": f"Bearer {settings.OLLAMA_API_KEY}"}


def _ollama_model(host: str) -> str:
    if _is_ollama_cloud_host(host):
        return settings.OLLAMA_CLOUD_MODEL
    return settings.OLLAMA_LOCAL_MODEL


def _is_ollama_cloud_host(host: str) -> bool:
    try:
        return httpx.URL(host).host in _OLLAMA_CLOUD_HOSTS
    except Exception:
        return host.removeprefix("https://").removeprefix("http://") in _OLLAMA_CLOUD_HOSTS


def _chat_with_ollama(prompt: str) -> dict:
    host = _ollama_host()
    headers = _ollama_headers(host)
    model = _ollama_model(host)
    if not model:
        raise LLMTransientError("Ollama model is not configured.")

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": 8000,
        },
    }
    with httpx.Client(timeout=120.0) as client:
        response = client.post(f"{host}/api/chat", json=payload, headers=headers)
        response.raise_for_status()
        return response.json()


def _call_llm_json(prompt: str, schema: Type[BaseModel]) -> BaseModel:
    try:
        response = _chat_with_ollama(prompt)
        content = response.get("message", {}).get("content", "")

        parsed = json.loads(_strip_json_fences(content))
        return TypeAdapter(schema).validate_python(parsed)
    except (json.JSONDecodeError, ValueError) as exc:
        raise LLMResponseError("LLM returned invalid analysis JSON.") from exc
    except Exception as exc:
        if not _is_transient_llm_error(exc):
            raise

        status_code = _status_code_from_exception(exc)
        logger.warning(
            "Transient LLM provider failure%s: %s",
            f" (HTTP {status_code})" if status_code else "",
            exc,
        )
        raise LLMTransientError(
            "The AI requirements analysis provider is temporarily unavailable. "
            "Please retry the request."
        ) from exc


def _sync_segment(extracted_text: str, file_name: str) -> SegmentationResponse:
    prompt = f"""Extract a list of requirements from the document.

Return JSON with this shape:
{{
  "file_name": "{file_name}",
  "requirements": [
    {{"id": "REQ-001", "text": "..."}}
  ]
}}

Rules:
- Use IDs REQ-001, REQ-002, ... in order.
- Keep the requirement text exactly as written.
- Do not add or rewrite content.

DOCUMENT:
{extracted_text}
"""
    return _call_llm_json(prompt, SegmentationResponse)


def _sync_evaluate(segmented: SegmentationResponse) -> AnalysisReport:
    reqs_json = json.dumps([req.model_dump() for req in segmented.requirements], indent=2)
    prompt = f"""You are an expert Requirements Engineer reviewing software requirements.
Analyze the following list of requirements and find defects such as ambiguity, incompleteness, or inconsistency.

Return JSON with this shape:
{{
  "file_name": "{segmented.file_name}",
  "requirements": {reqs_json},
  "issues": [
    {{
      "type": "Ambiguity",
      "requirement_id": "REQ-001",
      "evaluation_reasoning": "Explain why this is ambiguous...",
      "flagged_phrase": "exact phrase from text",
      "severity": "medium",
      "explanation": "...",
      "suggested_rewrite": "...",
      "impacted_quality_attribute": "..."
    }}
  ]
}}

CRITICAL RULES:
1. Every issue must have a "type" field matching EXACTLY one of: 
   Ambiguity, Incompleteness, Non-testability, Implementation leakage, Unrealistic constraints, Hidden dependencies, Compound requirement, Terminology inconsistency, Scope risk, Inconsistency
2. For "Inconsistency", provide requirement_id_a, phrase_a, requirement_id_b, phrase_b instead of requirement_id and flagged_phrase.
3. You must provide "evaluation_reasoning" for every issue.
4. Only flag phrases that appear EXACTLY verbatim in the requirement text.
5. If there are no issues, return an empty list [] for issues.

REQUIREMENTS TO ANALYZE:
{reqs_json}
"""
    return _call_llm_json(prompt, AnalysisReport)


async def segment_requirements(extracted_text: str, file_name: str) -> SegmentationResponse:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_segment, extracted_text, file_name)


async def analyze_requirements(extracted_text: str, file_name: str) -> AnalysisReport:
    segmented = await segment_requirements(extracted_text, file_name)
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_evaluate, segmented)
