"""LLM helpers for scan issue explanations."""

import asyncio
import hashlib
import json
import logging
import re
from pathlib import Path

import httpx
from ollama import AsyncClient

from app.core.config import settings
from app.shared.utils import (
    get_ollama_host,
    get_ollama_headers,
    get_ollama_model,
    OllamaConfigError,
)



logger = logging.getLogger("sca.llm")

_client = None
_client_base_url = None
_client_lock = asyncio.Lock()


async def _get_client(base_url: str):
    global _client, _client_base_url
    normalized_base_url = base_url.rstrip("/")
    if not normalized_base_url:
        logger.warning("OLLAMA_BASE_URL is empty - LLM enrichment will be skipped")
        return None

    try:
        headers = get_ollama_headers(normalized_base_url)
    except OllamaConfigError as exc:
        logger.warning(str(exc))
        return None

    async with _client_lock:
        if _client is None or _client_base_url != normalized_base_url:
            _client = AsyncClient(
                host=normalized_base_url,
                headers=headers,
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
    try:
        host = get_ollama_host()
        model = get_ollama_model(host)
        if not model:
            return "[!] Ollama model is not configured. Skipping LLM explanation."
        _ = get_ollama_headers(host)
    except OllamaConfigError as exc:
        return f"[!] LLM service error: {exc}"

    client = await _get_client(host)
    if client is None:
        return "[!] OLLAMA_BASE_URL not set. Skipping LLM explanation."

    try:
        prompt = _build_prompt(issue, code)
        response = await client.chat(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            options={
                "temperature": 0.3,
                "num_predict": settings.LLM_MAX_TOKENS,
            },
        )
        if hasattr(response, "message") and hasattr(response.message, "content"):
            content = response.message.content
        elif isinstance(response, dict):
            content = response.get("message", {}).get("content", "")
        else:
            content = str(response)

        if not content:
            return "[!] LLM service error: empty response from Ollama"
        return content
    except Exception as exc:
        logger.error("LLM service error for %s: %s", issue.get("file", "?"), exc)
        return "[!] LLM service error: request failed"


async def close_llm_client() -> None:
    global _client, _client_base_url
    async with _client_lock:
        if _client is not None:
            _client = None
            _client_base_url = None



def _parse_llm_response(response: str) -> dict:
    result = {"summary": "", "classification": "", "fix": ""}
    if not response:
        return result
    if response.startswith("[!]"):
        result["summary"] = response
        return result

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
    try:
        host = get_ollama_host()
        model = get_ollama_model(host)
    except OllamaConfigError:
        model = ""

    payload = {
        "model": model,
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
    analysis = {
        "summary": str(payload.get("summary", "")),
        "classification": str(payload.get("classification", "")),
        "fix": str(payload.get("fix", "")),
    }
    if not _is_complete_analysis(analysis):
        return None
    return analysis


def _write_cached_analysis(issue: dict, analysis: dict) -> None:
    if not settings.SCA_LLM_CACHE_ENABLED:
        return
    if not _is_complete_analysis(analysis):
        return
    path = _analysis_cache_path(issue)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        logger.debug("Could not write LLM cache entry: %s", exc)


def _is_complete_analysis(analysis: dict) -> bool:
    return all(
        (text := str(analysis.get(field, "")).strip()) and not text.startswith("[!]")
        for field in ("summary", "classification", "fix")
    )


async def enrich_issues_with_llm(
    issues: list,
    enable_llm: bool,
    max_workers: int = 10,
) -> tuple[list, str]:
    empty = {"summary": "", "classification": "", "fix": ""}

    if not enable_llm:
        for issue in issues:
            issue["llm_analysis"] = dict(empty)
        return issues, "skipped"

    try:
        host = get_ollama_host()
        model = get_ollama_model(host)
        if not model:
            raise OllamaConfigError("Ollama model is not configured.")
        _ = get_ollama_headers(host)
    except OllamaConfigError as exc:
        logger.warning(
            "LLM enrichment requested but Ollama configuration is incomplete - %s",
            exc,
        )
        for issue in issues:
            issue["llm_analysis"] = dict(empty)
        return issues, "not_configured"

    sem = asyncio.Semaphore(max_workers)
    tasks = []
    task_indexes: list[int] = []
    code_to_representative: dict[tuple[str, str, str], int] = {}
    representative_to_dupes: dict[int, list[int]] = {}

    for index, issue in enumerate(issues):
        code = issue.get("code", "").strip()
        if not code:
            issue["llm_analysis"] = dict(empty)
            continue
        dedup_key = (code, issue.get("category", ""), issue.get("rule_id", ""))
        if dedup_key in code_to_representative:
            representative = code_to_representative[dedup_key]
            representative_to_dupes[representative].append(index)
        else:
            code_to_representative[dedup_key] = index
            representative_to_dupes[index] = []
            tasks.append(_process_single_issue(index, issue, sem))
            task_indexes.append(index)

    results = await asyncio.gather(*tasks, return_exceptions=True)
    for task_index, result in zip(task_indexes, results):
        if isinstance(result, BaseException):
            logger.error("LLM task error: %s", result)
            analysis = {
                "summary": "[!] LLM analysis failed.",
                "classification": "",
                "fix": "",
            }
            issues[task_index]["llm_analysis"] = analysis
            for duplicate_index in representative_to_dupes.get(task_index, []):
                issues[duplicate_index]["llm_analysis"] = dict(analysis)
            continue
        index, analysis = result
        issues[index]["llm_analysis"] = analysis
        for duplicate_index in representative_to_dupes.get(index, []):
            issues[duplicate_index]["llm_analysis"] = dict(analysis)

    attempted = [issue for issue in issues if str(issue.get("code", "")).strip()]
    successful = sum(
        _is_complete_analysis(issue.get("llm_analysis", {}))
        for issue in attempted
    )
    if attempted and successful == 0:
        return issues, "failed"
    if successful < len(attempted):
        return issues, "partial"
    return issues, "completed"
