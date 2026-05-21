"""LLM-backed requirements analysis."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Type

import httpx
from pydantic import BaseModel, TypeAdapter

from app.core.config import settings

from .schemas import AnalysisReport, SegmentationResponse

_executor = ThreadPoolExecutor(max_workers=settings.MAX_CONCURRENT_ANALYSES)


def _strip_json_fences(text: str) -> str:
    content = text.strip()
    if content.startswith("```"):
        content = content.split("```", 2)[1]
    return content.strip()


def _call_llm_json(prompt: str, schema: Type[BaseModel]) -> BaseModel:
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
    parsed = json.loads(_strip_json_fences(content))
    return TypeAdapter(schema).validate_python(parsed)


def _sync_analyze_all(extracted_text: str, file_name: str) -> AnalysisReport:
    prompt = f"""Extract requirements and analyze them in one pass.

Return JSON with this shape:
{{
  "file_name": "{file_name}",
  "requirements": [
    {{"id": "REQ-001", "text": "..."}}
  ],
  "issues": []
}}

Rules:
- Use IDs REQ-001, REQ-002, ... in order.
- Keep requirement text exactly as written.
- Check every requirement and return zero or more issue entries.
- Only flag phrases that appear verbatim in the requirement text.
- Include a suggested rewrite that removes the issue while preserving intent.
- If no issues are found, return an empty "issues" list.

DOCUMENT:
{extracted_text}
"""
    return _call_llm_json(prompt, AnalysisReport)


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


async def analyze_requirements(extracted_text: str, file_name: str) -> AnalysisReport:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_analyze_all, extracted_text, file_name)


async def segment_requirements(extracted_text: str, file_name: str) -> SegmentationResponse:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _sync_segment, extracted_text, file_name)
