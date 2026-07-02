import pytest


def test_ollama_cloud_requires_api_key(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import LLMTransientError, _ollama_headers

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "")

    with pytest.raises(LLMTransientError, match="OLLAMA_API_KEY is required"):
        _ollama_headers("https://ollama.com")


def test_ollama_cloud_headers_use_bearer_token(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "test-key")

    from app.modules.textual_analysis.analyzer import _ollama_headers

    assert _ollama_headers("https://ollama.com") == {
        "Authorization": "Bearer test-key",
    }


def test_local_ollama_app_does_not_require_api_key(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_headers

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "")

    assert _ollama_headers("http://localhost:11434") == {}


def test_local_ollama_app_ignores_api_key(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_headers

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "ignored-key")

    assert _ollama_headers("http://host.docker.internal:11434") == {}


def test_ollama_model_uses_cloud_model_for_cloud_host(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_model

    monkeypatch.setattr(settings, "OLLAMA_CLOUD_MODEL", "qwen3-coder:480b")

    assert _ollama_model("https://ollama.com") == "qwen3-coder:480b"


def test_ollama_model_uses_local_model_for_local_host(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_model

    monkeypatch.setattr(settings, "OLLAMA_LOCAL_MODEL", "qwen3-coder:480b-cloud")

    assert _ollama_model("http://host.docker.internal:11434") == "qwen3-coder:480b-cloud"


@pytest.mark.asyncio
async def test_requirements_route_rejects_unsupported_formats(client):
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert "Unsupported file format" in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_maps_transient_llm_errors_to_503(client, monkeypatch):
    from app.modules.textual_analysis import service
    from app.modules.textual_analysis.analyzer import LLMTransientError

    async def fail_analysis(extracted_text: str, file_name: str):
        raise LLMTransientError(
            "The AI requirements analysis provider is temporarily unavailable. "
            "Please retry the request."
        )

    monkeypatch.setattr(service, "analyze_requirements", fail_analysis)

    response = await client.post(
        "/api/v1/requirements/analyze",
        files={
            "file": (
                "requirements.csv",
                b"id,text\n1,The system shall authenticate users.\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 503
    assert "temporarily unavailable" in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_rejects_empty_file(client):
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.csv", b"", "text/csv")},
    )
    assert response.status_code == 400
    assert "Uploaded file is empty." in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_rejects_invalid_pdf_signature(client):
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.pdf", b"not-a-pdf-signature", "application/pdf")},
    )
    assert response.status_code == 400
    assert "Invalid PDF file" in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_rejects_invalid_docx_signature(client):
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.docx", b"not-a-zip-signature", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 400
    assert "Invalid file structure" in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_rejects_spoofed_docx(client):
    import zipfile
    import io
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        zf.writestr("test.txt", "hello")
    
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.docx", zip_buffer.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 400
    assert "word/document.xml' is missing" in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_rejects_csv_with_null_byte(client):
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.csv", b"id,text\n1,hello\x00world\n", "text/csv")},
    )
    assert response.status_code == 400
    assert "CSV file contains invalid binary character" in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_maps_llm_response_error_to_502(client, monkeypatch):
    from app.modules.textual_analysis import service
    from app.modules.textual_analysis.analyzer import LLMResponseError

    async def fail_analysis(extracted_text: str, file_name: str):
        raise LLMResponseError("LLM returned empty requirements list.")

    monkeypatch.setattr(service, "analyze_requirements", fail_analysis)

    response = await client.post(
        "/api/v1/requirements/analyze",
        files={
            "file": (
                "requirements.csv",
                b"id,text\n1,The system shall authenticate users.\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 502
    assert "LLM returned empty requirements" in response.json()["detail"]


def test_validate_llm_result_segmentation_empty():
    from app.modules.textual_analysis.analyzer import _validate_llm_result, LLMResponseError
    from app.modules.textual_analysis.schemas import SegmentationResponse
    
    data = SegmentationResponse(file_name="test.txt", requirements=[])
    with pytest.raises(LLMResponseError, match="empty requirements list"):
        _validate_llm_result(data)


def test_validate_llm_result_analysis_referential_integrity():
    from app.modules.textual_analysis.analyzer import _validate_llm_result, LLMResponseError
    from app.modules.textual_analysis.schemas import AnalysisReport, SegmentedRequirement, RequirementIssue
    
    req = SegmentedRequirement(id="REQ-001", text="The system must be secure.")
    issue = RequirementIssue(
        type="Ambiguity",
        requirement_id="REQ-002",
        evaluation_reasoning="reasoning",
        flagged_phrase="secure",
        severity="medium",
        explanation="expl",
        suggested_rewrite="rewrite",
        impacted_quality_attribute="security"
    )
    report = AnalysisReport(file_name="test.txt", requirements=[req], issues=[issue])
    with pytest.raises(LLMResponseError, match="references non-existent requirement ID"):
        _validate_llm_result(report)


def test_validate_llm_result_analysis_verbatim():
    from app.modules.textual_analysis.analyzer import _validate_llm_result, LLMResponseError
    from app.modules.textual_analysis.schemas import AnalysisReport, SegmentedRequirement, RequirementIssue
    
    req = SegmentedRequirement(id="REQ-001", text="The system must be secure.")
    issue = RequirementIssue(
        type="Ambiguity",
        requirement_id="REQ-001",
        evaluation_reasoning="reasoning",
        flagged_phrase="fast",
        severity="medium",
        explanation="expl",
        suggested_rewrite="rewrite",
        impacted_quality_attribute="security"
    )
    report = AnalysisReport(file_name="test.txt", requirements=[req], issues=[issue])
    with pytest.raises(LLMResponseError, match="flagged phrase 'fast' is not verbatim"):
        _validate_llm_result(report)


def test_missing_measurements_issue_type_is_supported():
    from app.modules.textual_analysis.schemas import AnalysisReport, SegmentedRequirement, RequirementIssue

    req = SegmentedRequirement(
        id="REQ-001",
        text="The system shall respond quickly.",
        requirement_type="non-functional",
    )
    issue = RequirementIssue(
        type="Missing measurements",
        requirement_id="REQ-001",
        evaluation_reasoning="The performance target has no measurable threshold.",
        flagged_phrase="quickly",
        severity="medium",
        explanation="The requirement cannot be objectively verified without a response-time target.",
        suggested_rewrite="The system shall respond within [defined threshold] for [defined workload].",
        impacted_quality_attribute="performance",
    )

    report = AnalysisReport(file_name="test.txt", requirements=[req], issues=[issue])

    assert report.issues[0].type == "Missing measurements"
    assert report.requirements[0].requirement_type == "non-functional"


@pytest.mark.parametrize(
    "issue_type",
    [
        "Implementation leakage",
        "Unrealistic constraints",
        "Hidden dependencies",
        "Compound requirement",
        "Terminology inconsistency",
        "Scope risk",
    ],
)
def test_unsupported_issue_types_are_not_supported(issue_type):
    from pydantic import ValidationError
    from app.modules.textual_analysis.schemas import RequirementIssue

    with pytest.raises(ValidationError):
        RequirementIssue(
            type=issue_type,
            requirement_id="REQ-001",
            evaluation_reasoning="This type is no longer part of the taxonomy.",
            flagged_phrase="PostgreSQL",
            severity="medium",
            explanation="Unsupported issue type.",
            suggested_rewrite="Use a supported issue type.",
            impacted_quality_attribute="maintainability",
        )


def test_call_llm_json_retries_transient_provider_failure(monkeypatch):
    import httpx
    from app.modules.textual_analysis import analyzer
    from app.modules.textual_analysis.schemas import SegmentationResponse

    attempts = {"count": 0}

    def fake_chat(prompt: str):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise httpx.TimeoutException("timed out")
        return {
            "message": {
                "content": (
                    '{"file_name":"requirements.csv","requirements":['
                    '{"id":"REQ-001","text":"The system shall authenticate users.",'
                    '"requirement_type":"functional"}]}'
                )
            }
        }

    monkeypatch.setattr(analyzer, "_chat_with_ollama", fake_chat)
    monkeypatch.setattr(analyzer.time, "sleep", lambda delay: None)

    result = analyzer._call_llm_json("prompt", SegmentationResponse, pass_name="test pass")

    assert attempts["count"] == 2
    assert result.requirements[0].id == "REQ-001"


def test_call_llm_json_retries_invalid_response_shape(monkeypatch):
    from app.modules.textual_analysis import analyzer
    from app.modules.textual_analysis.schemas import SegmentationResponse

    attempts = {"count": 0}

    def fake_chat(prompt: str):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return {"message": {"content": '{"file_name":"requirements.csv","requirements":[]}'}}
        return {
            "message": {
                "content": (
                    '{"file_name":"requirements.csv","requirements":['
                    '{"id":"REQ-001","text":"The system shall authenticate users.",'
                    '"requirement_type":"functional"}]}'
                )
            }
        }

    monkeypatch.setattr(analyzer, "_chat_with_ollama", fake_chat)
    monkeypatch.setattr(analyzer.time, "sleep", lambda delay: None)

    result = analyzer._call_llm_json("prompt", SegmentationResponse, pass_name="test pass")

    assert attempts["count"] == 2
    assert result.requirements[0].text == "The system shall authenticate users."


def test_sync_evaluate_accepts_issues_only_llm_response(monkeypatch):
    from app.modules.textual_analysis import analyzer
    from app.modules.textual_analysis.schemas import IssueAnalysisResponse, SegmentationResponse, SegmentedRequirement

    segmented = SegmentationResponse(
        file_name="requirements.csv",
        requirements=[
            SegmentedRequirement(
                id="REQ-001",
                text="The system shall respond quickly.",
                requirement_type="non-functional",
            )
        ],
    )

    def fake_call(prompt, schema, *, pass_name):
        assert schema is IssueAnalysisResponse
        assert '"requirements"' not in prompt.split("Return JSON with this shape:", 1)[1].split("CRITICAL RULES:", 1)[0]
        return IssueAnalysisResponse(
            file_name="requirements.csv",
            issues=[
                {
                    "type": "Missing measurements",
                    "requirement_id": "REQ-001",
                    "evaluation_reasoning": "No measurable threshold is specified.",
                    "flagged_phrase": "quickly",
                    "severity": "medium",
                    "explanation": "The response-time target is subjective.",
                    "suggested_rewrite": "The system shall respond within [defined threshold].",
                    "impacted_quality_attribute": "performance",
                }
            ],
        )

    monkeypatch.setattr(analyzer, "_call_llm_json", fake_call)

    report = analyzer._sync_evaluate(segmented)

    assert report.requirements == segmented.requirements
    assert report.issues[0].type == "Missing measurements"


def test_sync_evaluate_prompt_uses_qa_lead_and_limited_taxonomy(monkeypatch):
    from app.modules.textual_analysis import analyzer
    from app.modules.textual_analysis.schemas import IssueAnalysisResponse, SegmentationResponse, SegmentedRequirement

    segmented = SegmentationResponse(
        file_name="requirements.csv",
        requirements=[
            SegmentedRequirement(
                id="REQ-001",
                text="The system shall authenticate users.",
                requirement_type="functional",
            )
        ],
    )

    def fake_call(prompt, schema, *, pass_name):
        assert "expert QA Lead" in prompt
        allowed_line = prompt.split('Every issue must have a "type" field matching EXACTLY one of:', 1)[1]
        allowed_line = allowed_line.split("\n", 2)[1]
        assert "Ambiguity" in allowed_line
        assert "Incompleteness" in allowed_line
        assert "Non-testability" in allowed_line
        assert "Missing measurements" in allowed_line
        assert "Inconsistency" in allowed_line
        assert "Unrealistic constraints" not in allowed_line
        assert "Hidden dependencies" not in allowed_line
        assert "Compound requirement" not in allowed_line
        assert "Terminology inconsistency" not in allowed_line
        assert "Scope risk" not in allowed_line
        return IssueAnalysisResponse(file_name="requirements.csv", issues=[])

    monkeypatch.setattr(analyzer, "_call_llm_json", fake_call)

    report = analyzer._sync_evaluate(segmented)

    assert report.issues == []
