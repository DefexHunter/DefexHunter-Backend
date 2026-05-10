"""LLM-powered requirements analysis."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Type

import httpx
from pydantic import BaseModel, TypeAdapter

from ..core.config import settings
from ..schemas.requirements import (
    AnalysisReport,
    SegmentationResponse,
)

logger = logging.getLogger("requirements.analyzer")

# Thread pool for blocking LLM calls
_executor = ThreadPoolExecutor(max_workers=settings.MAX_CONCURRENT_ANALYSES)


def _strip_json_fences(text: str) -> str:
    content = text.strip()
    if content.startswith("```"):
        content = content.split("```", 2)[1]
    return content.strip()


def _call_llm_json(prompt: str, schema: Type[BaseModel]) -> BaseModel:
    """Call the LLM and parse JSON into the provided schema."""
    url = f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    payload: Dict[str, Any] = {
        "model": settings.LLM_MODEL,
        "messages": [
            {"role": "system", "content": "Return only valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }

    with httpx.Client(timeout=60.0) as client:
        response = client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

    content = data["choices"][0]["message"]["content"]
    json_text = _strip_json_fences(content)
    parsed = json.loads(json_text)
    return TypeAdapter(schema).validate_python(parsed)


def _sync_segment(extracted_text: str, file_name: str) -> SegmentationResponse:
    prompt_text = f"""Extract a list of requirements from the document.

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
    return _call_llm_json(prompt_text, SegmentationResponse)


def _sync_analyze_all(extracted_text: str, file_name: str) -> AnalysisReport:
    prompt_text = f"""Extract requirements and analyze them in one pass.

Return JSON with this shape:
{{
  "file_name": "{file_name}",
  "requirements": [
    {{"id": "REQ-001", "text": "..."}}
  ],
  "issues": [
    {{
      "type": "Ambiguity" | "Incompleteness" | "Non-testability" | "Implementation leakage" |
              "Unrealistic constraints" | "Hidden dependencies" | "Compound requirement" |
              "Terminology inconsistency" | "Scope risk",
      "requirement_id": "REQ-001",
      "flagged_phrase": "...",
      "severity": "low" | "medium" | "high",
      "explanation": "...",
      "suggested_rewrite": "...",
      "impacted_quality_attribute": "..."
    }},
    {{
      "type": "Inconsistency",
      "requirement_id_a": "REQ-002",
      "phrase_a": "...",
      "requirement_id_b": "REQ-011",
      "phrase_b": "...",
      "severity": "low" | "medium" | "high",
      "explanation": "...",
      "suggested_rewrite": "...",
      "impacted_quality_attribute": "..."
    }}
  ]
}}

Rules:
- Use IDs REQ-001, REQ-002, ... in order.
- Keep requirement text exactly as written.
- Check every requirement; return zero or more issues per requirement.
- If multiple problems exist in one requirement, include multiple issue entries.
- Only flag phrases that appear verbatim in the requirement text.
- Ambiguity: vague or subjective terms, unclear references, or multiple interpretations.
- Incompleteness: missing actor, condition, trigger, or measurable criterion.
- Non-testability: cannot be verified by objective test or measurement.
- Implementation leakage: prescribes design or technology instead of intent.
- Unrealistic constraints: infeasible performance, cost, or schedule claims.
- Hidden dependencies: relies on external systems, data, or assumptions not stated.
- Compound requirement: multiple distinct requirements joined with "and", "or", etc.
- Terminology inconsistency: same concept named differently or conflicting terms.
- Scope risk: broad or undefined boundaries that can expand unexpectedly.
- Inconsistency: conflicting statements across two requirements; always reference two requirements.
- Include a suggested rewrite that removes the issue while preserving intent.
- Impacted quality attribute: one of "functional", "performance", "security", "reliability",
  "usability", "maintainability", "portability", "compliance", "operability".
- Do not suggest fixes beyond the rewrite or include severity rationale outside "explanation".
- If no issues are found, return an empty "issues" list.

DOCUMENT:
{extracted_text}
"""
    return _call_llm_json(prompt_text, AnalysisReport)


async def segment_requirements(extracted_text: str, file_name: str) -> SegmentationResponse:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_segment, extracted_text, file_name)


async def analyze_requirements(extracted_text: str, file_name: str) -> AnalysisReport:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_analyze_all, extracted_text, file_name)
