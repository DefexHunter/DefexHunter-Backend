"""LLM service for generating issue explanations (parameterized token)."""

from concurrent.futures import ThreadPoolExecutor, as_completed

import threading

from huggingface_hub import InferenceClient

_client = None
_client_token = None
_client_lock = threading.Lock()


def _get_client(token: str):
    """Get or create the singleton InferenceClient."""
    global _client, _client_token

    # Fast path: no token means we cannot create a client at all.
    if not token:
        return None

    # Double-checked locking to safely initialize or update the singleton.
    if _client is None or _client_token != token:
        with _client_lock:
            if _client is None or _client_token != token:
                _client = InferenceClient(token=token)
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


def get_llm_explanation(issue: dict, code: str, token: str) -> str:
    """Get LLM-powered explanation for a security issue."""
    client = _get_client(token)
    if client is None:
        return "[!] HUGGINGFACE_TOKEN not set. Skipping LLM explanation."

    try:
        prompt = _build_prompt(issue, code)
        response = client.chat_completion(
            model="Qwen/Qwen3-Coder-Next",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=512,
            temperature=0.3,
        )
        return response.choices[0].message.content
    except Exception as e:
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


def _process_single_issue(args_tuple):
    """Process a single issue with LLM (used by thread pool)."""
    index, issue, total, token = args_tuple
    response = get_llm_explanation(issue, issue.get("code", ""), token)
    parsed = _parse_llm_response(response)
    return index, {
        "summary": parsed["summary"],
        "classification": parsed["classification"],
        "fix": parsed["fix"],
    }


def enrich_issues_with_llm(
    issues: list,
    enable_llm: bool,
    token: str = "",
    max_workers: int = 7,
) -> list:
    """Add LLM analysis fields to each issue using parallel requests."""
    empty = {"summary": "", "classification": "", "fix": ""}

    if not enable_llm:
        for issue in issues:
            issue["llm_analysis"] = dict(empty)
        return issues

    tasks = []
    for i, issue in enumerate(issues):
        if issue.get("code"):
            tasks.append((i, issue, len(issues), token))
        else:
            issue["llm_analysis"] = dict(empty)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_process_single_issue, t): t for t in tasks}
        for future in as_completed(futures):
            try:
                idx, analysis = future.result()
                issues[idx]["llm_analysis"] = analysis
            except Exception:
                idx = futures[future][0]
                issues[idx]["llm_analysis"] = dict(empty)

    return issues
