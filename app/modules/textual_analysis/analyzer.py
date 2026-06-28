"""LLM-backed requirements analysis."""

import asyncio
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Type

import httpx
from pydantic import BaseModel, TypeAdapter

from app.core.config import settings
from app.shared.utils import (
    is_ollama_cloud_host as _is_ollama_cloud_host,
    get_ollama_host as _get_ollama_host,
    get_ollama_headers as _get_ollama_headers,
    get_ollama_model as _ollama_model,
    OllamaConfigError,
)

from .schemas import AnalysisReport, IssueAnalysisResponse, SegmentationResponse

logger = logging.getLogger("textual_analysis.analyzer")
_executor = ThreadPoolExecutor(max_workers=settings.MAX_CONCURRENT_ANALYSES)
_RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_LLM_MAX_ATTEMPTS = 3
_LLM_RETRY_BASE_DELAY_SECONDS = 1.0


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
    if isinstance(exc, LLMTransientError):
        return True
    status_code = _status_code_from_exception(exc)
    if status_code in _RETRYABLE_STATUS_CODES:
        return True
    name = exc.__class__.__name__.lower()
    return "timeout" in name or "connect" in name or "network" in name


def _ollama_host() -> str:
    try:
        return _get_ollama_host()
    except OllamaConfigError as exc:
        raise LLMTransientError(str(exc)) from exc


def _ollama_headers(host: str) -> dict[str, str]:
    try:
        return _get_ollama_headers(host)
    except OllamaConfigError as exc:
        raise LLMTransientError(str(exc)) from exc


def _chat_with_ollama(prompt: str) -> dict:
    host = _ollama_host()
    headers = _ollama_headers(host)
    model = _ollama_model(host)
    if not model:
        raise LLMTransientError("Ollama model is not configured.")

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a senior software requirements analyst. "
                    "Return only valid JSON that matches the requested schema. "
                    "Do not include markdown, commentary, or hidden reasoning."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "format": "json",
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 20000,
        },
    }
    with httpx.Client(timeout=600.0) as client:
        response = client.post(f"{host}/api/chat", json=payload, headers=headers)
        response.raise_for_status()
        return response.json()


def _ensure_complete_ollama_response(response: dict, pass_name: str) -> None:
    done = response.get("done")
    done_reason = response.get("done_reason")
    if done is False or done_reason in {"length", "num_predict"}:
        raise LLMTransientError(
            f"Ollama stopped before completing the {pass_name} response."
        )


def _validate_issues_against_requirements(
    issues: list,
    requirements: list,
) -> None:
    req_ids = {req.id for req in requirements}
    req_texts = {req.id: req.text for req in requirements}

    for issue in issues:
        if issue.type == "Inconsistency":
            req_a = getattr(issue, "requirement_id_a", None)
            req_b = getattr(issue, "requirement_id_b", None)
            phrase_a = getattr(issue, "phrase_a", None)
            phrase_b = getattr(issue, "phrase_b", None)

            if req_a not in req_ids:
                raise LLMResponseError(
                    f"Inconsistency issue references non-existent requirement ID A: '{req_a}'."
                )
            if req_b not in req_ids:
                raise LLMResponseError(
                    f"Inconsistency issue references non-existent requirement ID B: '{req_b}'."
                )
            if phrase_a not in req_texts[req_a]:
                raise LLMResponseError(
                    f"Inconsistency issue phrase A '{phrase_a}' is not verbatim in requirement '{req_a}'."
                )
            if phrase_b not in req_texts[req_b]:
                raise LLMResponseError(
                    f"Inconsistency issue phrase B '{phrase_b}' is not verbatim in requirement '{req_b}'."
                )
        else:
            req_id = getattr(issue, "requirement_id", None)
            flagged = getattr(issue, "flagged_phrase", None)

            if req_id not in req_ids:
                raise LLMResponseError(
                    f"Issue references non-existent requirement ID: '{req_id}'."
                )
            if flagged not in req_texts[req_id]:
                raise LLMResponseError(
                    f"Issue flagged phrase '{flagged}' is not verbatim in requirement '{req_id}'."
                )


def _validate_llm_result(validated: BaseModel) -> None:
    if isinstance(validated, SegmentationResponse):
        if not validated.requirements:
            raise LLMResponseError("LLM returned an empty requirements list.")
        for req in validated.requirements:
            if not req.id or not req.id.strip():
                raise LLMResponseError("Requirement ID cannot be empty.")
            if not req.text or not req.text.strip():
                raise LLMResponseError(f"Requirement text for ID '{req.id}' cannot be empty.")
    elif isinstance(validated, AnalysisReport):
        _validate_issues_against_requirements(validated.issues, validated.requirements)


def _retry_delay(attempt: int) -> float:
    return _LLM_RETRY_BASE_DELAY_SECONDS * (2 ** (attempt - 1))


def _call_llm_json(
    prompt: str,
    schema: Type[BaseModel],
    *,
    pass_name: str = "requirements analysis",
) -> BaseModel:
    last_response_error: LLMResponseError | None = None

    for attempt in range(1, _LLM_MAX_ATTEMPTS + 1):
        content = ""
        try:
            response = _chat_with_ollama(prompt)
            _ensure_complete_ollama_response(response, pass_name)
            content = response.get("message", {}).get("content", "")

            parsed = json.loads(_strip_json_fences(content))
            validated = TypeAdapter(schema).validate_python(parsed)
            _validate_llm_result(validated)
            return validated
        except (json.JSONDecodeError, ValueError, LLMResponseError) as exc:
            logger.warning(
                "LLM %s JSON parsing/validation failed on attempt %s/%s. Raw content: %s",
                pass_name,
                attempt,
                _LLM_MAX_ATTEMPTS,
                content,
            )
            last_response_error = LLMResponseError(f"LLM returned invalid analysis JSON: {exc}")
        except Exception as exc:
            if not _is_transient_llm_error(exc):
                raise

            status_code = _status_code_from_exception(exc)
            logger.warning(
                "Transient LLM provider failure during %s on attempt %s/%s%s: %s",
                pass_name,
                attempt,
                _LLM_MAX_ATTEMPTS,
                f" (HTTP {status_code})" if status_code else "",
                exc,
            )
            last_response_error = None

        if attempt < _LLM_MAX_ATTEMPTS:
            time.sleep(_retry_delay(attempt))

    if last_response_error is not None:
        raise last_response_error

    raise LLMTransientError(
        "The AI requirements analysis provider is temporarily unavailable. "
        "Please retry the request."
    )


def _sync_segment(extracted_text: str, file_name: str) -> SegmentationResponse:
    prompt = f"""Extract atomic software requirements from the document and classify each one.

Functional requirements describe behavior, features, user/system actions, workflows, business rules, or externally visible system responses.
Non-functional requirements describe quality attributes, constraints, operating conditions, compliance, performance, reliability, security, usability, maintainability, scalability, availability, capacity, recovery, compatibility, or resource limits.

Return JSON with this shape:
{{
  "file_name": "{file_name}",
  "requirements": [
    {{"id": "FR-001", "text": "...", "requirement_type": "functional"}},
    {{"id": "NFR-001", "text": "...", "requirement_type": "non-functional"}}
  ]
}}

Rules:
- For Functional requirements, use IDs containing 'FR' in order (e.g., FR-001, FR-002, ...).
- For Non-Functional requirements, use IDs containing 'NFR' in order (e.g., NFR-001, NFR-002, ...).
- Extract both functional and non-functional requirements.
- Split compound statements into separate atomic requirements only when the original text clearly contains multiple independent requirements.
- Keep each requirement text exactly as written in the document. Do not paraphrase.
- Set requirement_type to exactly "functional" or "non-functional".
- Do not invent requirements, assumptions, thresholds, or missing details.

DOCUMENT:
{extracted_text}
"""
    return _call_llm_json(prompt, SegmentationResponse, pass_name="requirement segmentation")


def _sync_evaluate(segmented: SegmentationResponse) -> AnalysisReport:
    reqs_json = json.dumps([req.model_dump() for req in segmented.requirements], indent=2)
    prompt = f"""You are an expert QA Lead reviewing software requirements for testability and release readiness.
Analyze the following list of functional and non-functional requirements and report only clear requirement quality defects from the allowed issue types.

Definitions:
- Ambiguity: detects wording that has multiple reasonable interpretations or cannot be objectively understood without additional clarification. This includes adverbs and qualitative adjectives describing behavior without defining objectively observable conditions. Examples include fast, user-friendly, easy, quickly, efficiently, gracefully, clearly, meaningfully, reliably, as needed, when needed, where appropriate, as required, when appropriate, or similar context-dependent expressions. Do not report well-established engineering terminology (e.g., JWT authentication, OAuth 2.0, AES-256, bcrypt hashing, Docker, modular architecture) as ambiguous unless it genuinely introduces multiple interpretations.
- Incompleteness: report only when missing information prevents correct implementation, objective testing, or stakeholder understanding. Do not report incompleteness merely because additional details could be added.
- Non-testability: report only when no objective inspection, measurement, or acceptance test can determine whether the requirement has been satisfied. Do not report this issue if the requirement is testable through normal functional testing even if implementation details are omitted.
- Missing measurements: report this issue only for quantitative quality attributes such as performance, scalability, availability, reliability, capacity, resource usage, throughput, latency, recovery time, or similar measurable characteristics when no objective metric or threshold is specified. A measurable quality expectation expressed using qualitative performance language (e.g., fast, efficient, responsive, optimized, scalable, reliable) should normally be reported if no measurable acceptance criterion exists. Do not report this issue for purely functional capabilities or architectural features.
- Inconsistency: detects requirements that contradict other requirements or impose incompatible constraints.

QA reporting threshold:
- Only report an issue when it would materially block objective testing, acceptance, implementation clarification, or stakeholder agreement.
- Do not flag a requirement merely because it could be more detailed.
- Do not assume every functional requirement must include every actor, input, output, exception, and boundary value if the requirement is already objectively understandable and testable.
- For non-functional requirements, report Missing measurements only when the requirement states a quality attribute but lacks a measurable metric or threshold.
- Prefer returning no issue over weak, speculative, or stylistic findings.
- If uncertain, prefer not to report stylistic improvements. However, report clear ambiguity, missing measurements, inconsistencies, or non-testability whenever they are likely to cause different implementations or make objective verification difficult.

Return JSON with this shape:
{{
  "file_name": "{segmented.file_name}",
  "issues": [
    {{
      "type": "Ambiguity",
      "requirement_id": "FR-001",
      "evaluation_reasoning": "Explain why this is ambiguous...",
      "flagged_phrase": "exact phrase from text",
      "severity": "medium",
      "explanation": "Detailed user-facing explanation...",
      "suggested_rewrite": "Precise and testable version...",
      "impacted_quality_attribute": "Security"
    }},
    {{
      "type": "Inconsistency",
      "requirement_id_a": "FR-001",
      "phrase_a": "verbatim conflict phrase from A",
      "requirement_id_b": "FR-002",
      "phrase_b": "verbatim conflict phrase from B",
      "evaluation_reasoning": "Explain why these are contradictory...",
      "severity": "high",
      "explanation": "Detailed explanation of the contradiction...",
      "suggested_rewrite": "Rewrite resolving the conflict...",
      "impacted_quality_attribute": "Consistency"
    }}
  ]
}}

CRITICAL RULES:
1. Every issue must have a "type" field matching EXACTLY one of: 
   Ambiguity, Incompleteness, Non-testability, Missing measurements, Inconsistency
2. For "Inconsistency", you must provide requirement_id_a, phrase_a, requirement_id_b, phrase_b instead of requirement_id and flagged_phrase. All other fields (evaluation_reasoning, severity, explanation, suggested_rewrite, and impacted_quality_attribute) are STRICTLY REQUIRED for Inconsistency issues as well.
3. You must provide "evaluation_reasoning" for every issue.
4. Only flag phrases that appear EXACTLY verbatim in the requirement text. Never use ellipses (...) or shorten/paraphrase the flagged phrases; they must be direct verbatim copies from the text.
5. For all non-Inconsistency issues, flagged_phrase must be the smallest exact phrase that supports the issue.
6. suggested_rewrite must preserve the original intent without inventing numerical values, technologies, limits, workloads, algorithms, or implementation details that are not implied by the requirement. If a measurable threshold is missing, use placeholders such as <defined threshold>, <specified response time>, or <required workload> rather than fabricated values.
7. If a measurable threshold is missing, use type "Missing measurements" or "Non-testability" and recommend an acceptance criterion placeholder only when the source document does not provide a real number.
8. Do not include the requirements array in the response. Return only file_name and issues.
9. At most one primary issue per requirement unless there are clearly independent defects.
10. If there are no clear issues, return an empty list [] for issues.
11. Never invent numerical values, percentages, time limits, workloads, capacities, technologies, algorithms, or implementation details that are not explicitly stated or strongly implied by the source requirement.
12. Common software engineering terminology such as JWT, OAuth, Docker, bcrypt, AES, REST API, modular architecture, configurable parameters, background processing, caching, and progress indicators should not be considered ambiguous solely because they could be further specified.
13. Ensure that every issue object in the issues list is fully completed with all required fields. Do not truncate the JSON output.
14. Report defects that are commonly recognized in software requirements engineering literature, even when the requirement could still be implemented, provided the defect significantly reduces clarity, measurability, or objective verification.

REQUIREMENTS TO ANALYZE:
{reqs_json}
"""
    evaluated = _call_llm_json(
        prompt,
        IssueAnalysisResponse,
        pass_name="requirement defect evaluation",
    )
    _validate_issues_against_requirements(evaluated.issues, segmented.requirements)
    return AnalysisReport(
        file_name=segmented.file_name,
        requirements=segmented.requirements,
        issues=evaluated.issues,
    )


async def segment_requirements(extracted_text: str, file_name: str) -> SegmentationResponse:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_segment, extracted_text, file_name)


async def analyze_requirements(extracted_text: str, file_name: str) -> AnalysisReport:
    segmented = await segment_requirements(extracted_text, file_name)
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_evaluate, segmented)
