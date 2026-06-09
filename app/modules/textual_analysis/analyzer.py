"""LLM-backed requirements analysis."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Type

from huggingface_hub import InferenceClient
from pydantic import BaseModel, TypeAdapter

from app.core.config import settings

from .schemas import AnalysisReport, SegmentationResponse

_executor = ThreadPoolExecutor(max_workers=settings.MAX_CONCURRENT_ANALYSES)


def _strip_json_fences(text: str) -> str:
    content = text.strip()
    if content.startswith("```"):
        content = content.split("```", 2)[1].strip()
        if content.lower().startswith("json"):
            content = content[4:].strip()
    return content


def _call_llm_json(prompt: str, schema: Type[BaseModel]) -> BaseModel:
    client = InferenceClient(api_key=settings.LLM_API_KEY)
    
    response = client.chat_completion(
        model=settings.LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=8000,
    )

    content = response.choices[0].message.content
    parsed = json.loads(_strip_json_fences(content))
    return TypeAdapter(schema).validate_python(parsed)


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
