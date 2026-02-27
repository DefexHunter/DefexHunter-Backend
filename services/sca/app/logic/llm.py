"""LLM service for generating issue explanations (parameterized token)."""

import asyncio
import logging

from huggingface_hub import AsyncInferenceClient

logger = logging.getLogger("sca.llm")

_client = None
_client_token = None


def _get_client(token: str):
    """Get or create the singleton AsyncInferenceClient."""
    global _client, _client_token
    if _client is None or _client_token != token:
        if not token:
            logger.warning("HUGGINGFACE_TOKEN is empty – LLM enrichment will be skipped")
            return None
        _client = AsyncInferenceClient(token=token)
        _client_token = token
    return _client


def _build_prompt(issue: dict, code: str) -> str:
    return f"""You are a senior engineer reviewing CodeQL findings. Be concise and precise.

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
<True positive / False positive / Unclear> — <short reason>

Fix:
<Concrete fix or say "No change needed">
"""


async def get_llm_explanation(issue: dict, code: str, token: str) -> str:
    """Get LLM-powered explanation for a security issue."""
    client = _get_client(token)
    if client is None:
        return "[!] HUGGINGFACE_TOKEN not set. Skipping LLM explanation."

    try:
        prompt = _build_prompt(issue, code)
        response = await client.chat_completion(
            model="Qwen/Qwen3-Coder-Next",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=512,
            temperature=0.3,
        )
        return response.choices[0].message.content
    except Exception as e:
        logger.error("LLM service error for %s: %s", issue.get("file", "?"), e)
        return f"[!] LLM service error: {e}"


def _parse_llm_response(response: str) -> dict:
    """Parse LLM response into structured fields."""
    result = {"summary": "", "classification": "", "fix": ""}

    if not response or response.startswith("[!]"):
        return result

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


async def _process_single_issue(index: int, issue: dict, token: str, sem: asyncio.Semaphore) -> tuple:
    """Process a single issue with LLM under a semaphore."""
    async with sem:
        response = await get_llm_explanation(issue, issue.get("code", ""), token)
    parsed = _parse_llm_response(response)
    return index, {
        "summary": parsed["summary"],
        "classification": parsed["classification"],
        "fix": parsed["fix"],
    }


async def enrich_issues_with_llm(
    issues: list,
    enable_llm: bool,
    token: str = "",
    max_workers: int = 10,
) -> tuple[list, str]:
    """Add LLM analysis fields to each issue using concurrent async requests.

    Returns (issues, llm_status) where llm_status is one of:
      "completed"  – LLM enrichment ran successfully
      "skipped"    – enable_llm was False
      "no_token"   – enable_llm was True but HUGGINGFACE_TOKEN is empty
    """
    empty = {"summary": "", "classification": "", "fix": ""}

    if not enable_llm:
        for issue in issues:
            issue["llm_analysis"] = dict(empty)
        return issues, "skipped"

    if not token:
        logger.warning("LLM enrichment requested but HUGGINGFACE_TOKEN is empty – skipping")
        for issue in issues:
            issue["llm_analysis"] = dict(empty)
        return issues, "no_token"

    sem = asyncio.Semaphore(max_workers)
    tasks = []
    for i, issue in enumerate(issues):
        if issue.get("code"):
            tasks.append(_process_single_issue(i, issue, token, sem))
        else:
            issue["llm_analysis"] = dict(empty)

    results = await asyncio.gather(*tasks, return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            logger.error("LLM task error: %s", result)
            continue
        idx, analysis = result
        issues[idx]["llm_analysis"] = analysis

    return issues, "completed"
