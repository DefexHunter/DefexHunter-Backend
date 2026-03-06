"""Gemini-powered requirements analysis."""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from google import genai
from google.genai import types

from ..core.config import settings
from ..schemas.requirements import ExtractionResponse

logger = logging.getLogger("requirements.analyzer")

# Thread pool for blocking Gemini calls
_executor = ThreadPoolExecutor(max_workers=settings.MAX_CONCURRENT_ANALYSES)


def _sync_analyze(content_parts: list) -> ExtractionResponse:
    """Synchronous Gemini analysis (runs in thread pool)."""
    client = genai.Client(api_key=settings.GEMINI_API_KEY)

    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash-lite",
            contents=content_parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ExtractionResponse,
                temperature=0.2,
            ),
        )

        if not response.parsed:
            raise ValueError("Gemini failed to return parsed JSON.")

        return response.parsed

    except Exception as e:
        logger.error(f"Gemini API error: {e}")
        raise


async def analyze_requirements(
        extracted_text: str,
        file_name: str,
        file_bytes: bytes = None,
        mime_type: str = None
) -> ExtractionResponse:
    """
    Analyze requirements using Gemini API.

    Args:
        extracted_text: Pre-extracted text from document
        file_name: Original file name
        file_bytes: Raw file bytes (for PDF)
        mime_type: MIME type (for PDF)

    Returns:
        ExtractionResponse with extracted requirements and defects
    """
    prompt_text = f"""You are an expert Software QA Engineer analyzing requirements documentation.

**TASK:**
1. Extract ALL requirements mentioned in the document
2. For each requirement, identify potential defects:
   - Ambiguity (vague terms like 'fast', 'user-friendly', 'soon')
   - Untestability (no measurable criteria)
   - Missing logic or incomplete specifications
   - Inconsistencies with other requirements

**IMPORTANT RULES:**
- Only extract requirements explicitly stated in the document
- Do not invent or hallucinate requirements
- Focus on what's written, not on system functionality
- If a requirement is clear and testable, leave potential_defects empty

**FILE:** {file_name}

**CONTENT:**
{extracted_text}
"""

    # For PDFs, use native PDF support
    if mime_type == "application/pdf":
        content_parts = [
            types.Part.from_bytes(data=file_bytes, mime_type=mime_type),
            prompt_text
        ]
    else:
        content_parts = [prompt_text]

    # Run blocking Gemini call in thread pool
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(_executor, _sync_analyze, content_parts)

    return result