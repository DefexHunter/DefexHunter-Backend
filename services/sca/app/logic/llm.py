"""LLM service for generating issue explanations via Ollama."""

import asyncio
import hashlib
import json
import logging
import re
from pathlib import Path

import httpx

from ..core.config import settings

logger = logging.getLogger("sca.llm")

_client = None
_client_base_url = None
_client_lock = asyncio.Lock()


async def _get_client(base_url: str):
    """Get or create the singleton Ollama HTTP client."""
    global _client, _client_base_url

    normalized_base_url = base_url.rstrip("/")
    if not normalized_base_url:
        logger.warning("OLLAMA_BASE_URL is empty - LLM enrichment will be skipped")
        return None

    async with _client_lock:
        if _client is None or _client_base_url != normalized_base_url:
            if _client is not None:
                await _client.aclose()
            _client = httpx.AsyncClient(
                base_url=normalized_base_url,
                timeout=httpx.Timeout(30.0, connect=5.0),
            )
            _client_base_url = normalized_base_url
        return _client


def _build_prompt(issue: dict, code: str) -> str:
    return f"""You are a senior engineer reviewing CodeQL findings. Be concise and precise. /no_think

Task:
Analyze the issue and the code snippet. State whether it is a true positive or false positive, and provide a short, clear explanation and fix.

ISSUE
Type     : {issue['category']}
Severity : {issue['severity']}
Message  : {issue['message']}
Location : {issue['file']}

CODE SNIPPET
{code}

RESPONSE FORMAT (STRICT)
Summary:
<One sentence describing the issue>

Classification:
<True positive / False positive / Unclear> - <short reason>

Fix:
<Concrete fix or say "No change needed">
"""


async def get_llm_explanation(issue: dict, code: str) -> str:
    """Get LLM-powered explanation for a security issue."""
    client = await _get_client(settings.OLLAMA_BASE_URL)
    if client is None:
        return "[!] OLLAMA_BASE_URL not set. Skipping LLM explanation."
    if not settings.OLLAMA_MODEL:
        return "[!] OLLAMA_MODEL not set. Skipping LLM explanation."

    try:
        prompt = _build_prompt(issue, code)
        response = await client.post(
            "/api/chat",
            json={
                "model": settings.OLLAMA_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "options": {
                    "temperature": 0.3,
                    "num_predict": settings.LLM_MAX_TOKENS,
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        content = payload.get("message", {}).get("content", "")
        if not content:
            return "[!] LLM service error: empty response from Ollama"
        return content
    except Exception as e:
        logger.error("LLM service error for %s: %s", issue.get("file", "?"), e)
        return f"[!] LLM service error: {e}"


async def close_llm_client() -> None:
    global _client, _client_base_url
    async with _client_lock:
        if _client is not None:
            await _client.aclose()
            _client = None
            _client_base_url = None


def _parse_llm_response(response: str) -> dict:
    """Parse LLM response into structured fields."""
    result = {"summary": "", "classification": "", "fix": ""}

    if not response:
        return result

    # Surface API/config errors in summary so they are visible in the response.
    if response.startswith("[!]"):
        result["summary"] = response
        return result

    # Qwen thinking models may wrap reasoning in <think>...</think> - strip it.
    response = re.sub(r"<think>.*?</think>", "", response, flags=re.DOTALL).strip()

    lines = response.strip().split("\n")
    current_field = None

    for line in lines:
        line_clean = line.strip().lower().replace("**", "").replace("*", "")

        if line_clean.startswith("summary"):
            current_field = "summary"
            content = line.replace("**", "").replace("*", "")
            if ":" in content:
                result["summary"] = content.split(":", 1)[1].strip()
        elif line_clean.startswith("classification"):
            current_field = "classification"
            content = line.replace("**", "").replace("*", "")
            if ":" in content:
                result["classification"] = content.split(":", 1)[1].strip()
        elif line_clean.startswith("fix"):
            current_field = "fix"
            content = line.replace("**", "").replace("*", "")
            if ":" in content:
                result["fix"] = content.split(":", 1)[1].strip()
        elif current_field and line.strip():
            result[current_field] += " " + line.strip()

    return result


async def _process_single_issue(index: int, issue: dict, sem: asyncio.Semaphore) -> tuple:
    """Process a single issue with LLM under a semaphore, with retry on transient errors."""
    cached = _read_cached_analysis(issue)
    if cached is not None:
        return index, cached

    max_retries = 3
    base_delay = 1.0
    response = "[!] LLM service error: all retries exhausted"

    for attempt in range(max_retries):
        async with sem:
            try:
                response = await asyncio.wait_for(
                    get_llm_explanation(issue, issue.get("code", "")),
                    timeout=30.0,
                )
            except asyncio.TimeoutError:
                response = "[!] LLM service error: request timed out"

        if not response.startswith("[!] LLM service error:"):
            break

        if attempt < max_retries - 1:
            wait = base_delay * (2 ** attempt)
            logger.warning(
                "LLM attempt %d/%d failed for %s - retrying in %.0fs",
                attempt + 1,
                max_retries,
                issue.get("file", "?"),
                wait,
            )
            await asyncio.sleep(wait)

    parsed = _parse_llm_response(response)
    analysis = {
        "summary": parsed["summary"],
        "classification": parsed["classification"],
        "fix": parsed["fix"],
    }
    if not response.startswith("[!]"):
        _write_cached_analysis(issue, analysis)
    return index, analysis


def _analysis_cache_path(issue: dict) -> Path:
    payload = {
        "model": settings.OLLAMA_MODEL,
        "rule_id": issue.get("rule_id", ""),
        "file": issue.get("file", ""),
        "category": issue.get("category", ""),
        "severity": issue.get("severity", ""),
        "message": issue.get("message", ""),
        "code": issue.get("code", ""),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(encoded).hexdigest()
    return Path(settings.SCA_LLM_CACHE_DIR) / f"{digest}.json"


def _read_cached_analysis(issue: dict) -> dict | None:
    if not settings.SCA_LLM_CACHE_ENABLED:
        return None
    path = _analysis_cache_path(issue)
    try:
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return {
        "summary": str(payload.get("summary", "")),
        "classification": str(payload.get("classification", "")),
        "fix": str(payload.get("fix", "")),
    }


def _write_cached_analysis(issue: dict, analysis: dict) -> None:
    if not settings.SCA_LLM_CACHE_ENABLED:
        return
    path = _analysis_cache_path(issue)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        logger.debug("Could not write LLM cache entry: %s", exc)


async def enrich_issues_with_llm(
    issues: list,
    enable_llm: bool,
    max_workers: int = 10,
) -> tuple[list, str]:
    """Add LLM analysis fields to each issue using concurrent async requests.

    Returns (issues, llm_status) where llm_status is one of:
      "completed"       - LLM enrichment ran successfully
      "skipped"         - enable_llm was False
      "not_configured"  - enable_llm was True but Ollama settings are missing
    """
    empty = {"summary": "", "classification": "", "fix": ""}

    if not enable_llm:
        for issue in issues:
            issue["llm_analysis"] = dict(empty)
        return issues, "skipped"

    if not settings.OLLAMA_BASE_URL or not settings.OLLAMA_MODEL:
        logger.warning(
            "LLM enrichment requested but Ollama configuration is incomplete - skipping"
        )
        for issue in issues:
            issue["llm_analysis"] = dict(empty)
        return issues, "not_configured"

    sem = asyncio.Semaphore(max_workers)
    tasks = []
    code_to_representative: dict[tuple[str, str, str], int] = {}
    representative_to_dupes: dict[int, list[int]] = {}

    for i, issue in enumerate(issues):
        code = issue.get("code", "").strip()
        if not code:
            issue["llm_analysis"] = dict(empty)
            continue
        dedup_key = (code, issue.get("category", ""), issue.get("rule_id", ""))
        if dedup_key in code_to_representative:
            rep = code_to_representative[dedup_key]
            representative_to_dupes[rep].append(i)
        else:
            code_to_representative[dedup_key] = i
            representative_to_dupes[i] = []
            tasks.append(_process_single_issue(i, issue, sem))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            logger.error("LLM task error: %s", result)
            continue
        idx, analysis = result
        issues[idx]["llm_analysis"] = analysis
        for dupe_idx in representative_to_dupes.get(idx, []):
            issues[dupe_idx]["llm_analysis"] = dict(analysis)

    return issues, "completed"
