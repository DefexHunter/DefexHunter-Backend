import json

import pytest

from app.modules.textual_analysis import analyzer
from app.modules.textual_analysis.analyzer import (
    LLMResponseError,
    LLMTransientError,
    _call_llm_json,
    _is_transient_llm_error,
    _status_code_from_exception,
    _strip_json_fences,
)
from app.modules.textual_analysis.schemas import SegmentationResponse


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class FakeHTTPError(Exception):
    def __init__(self, status_code):
        self.response = FakeResponse(status_code)


def test_strip_json_fences_removes_thinking_blocks_and_markdown():
    # Arrange
    content = """
    <think>internal notes</think>
    ```json
    {"file_name": "reqs.txt", "requirements": []}
    ```
    """

    # Act
    stripped = _strip_json_fences(content)

    # Assert
    assert stripped == '{"file_name": "reqs.txt", "requirements": []}'


def test_strip_json_fences_handles_plain_json_and_no_think_marker():
    # Arrange
    content = '/no_think prefix {"file_name": "plain.txt", "requirements": []} suffix'

    # Act
    stripped = _strip_json_fences(content)

    # Assert
    assert stripped == '{"file_name": "plain.txt", "requirements": []}'


def test_strip_json_fences_returns_trimmed_content_when_no_json_object_exists():
    # Arrange
    content = "  plain text  "

    # Act
    stripped = _strip_json_fences(content)

    # Assert
    assert stripped == "plain text"


def test_status_code_from_exception_reads_response_status_code():
    # Arrange
    http_error = FakeHTTPError(503)
    plain_error = Exception("plain")

    # Act
    http_status = _status_code_from_exception(http_error)
    plain_status = _status_code_from_exception(plain_error)

    # Assert
    assert http_status == 503
    assert plain_status is None


def test_status_code_from_exception_raises_for_non_numeric_status_code():
    # Arrange
    error = FakeHTTPError("bad")

    # Act / Assert
    with pytest.raises(ValueError):
        _status_code_from_exception(error)


def test_is_transient_llm_error_matches_retryable_status_and_network_names():
    # Arrange
    class NetworkFailure(Exception):
        pass

    retryable_error = FakeHTTPError(429)
    non_retryable_error = FakeHTTPError(400)
    network_error = NetworkFailure("network down")

    # Act
    retryable_result = _is_transient_llm_error(retryable_error)
    non_retryable_result = _is_transient_llm_error(non_retryable_error)
    network_result = _is_transient_llm_error(network_error)

    # Assert
    assert retryable_result is True
    assert non_retryable_result is False
    assert network_result is True


def test_is_transient_llm_error_matches_timeout_and_connect_class_names():
    # Arrange
    class TimeoutErrorFromProvider(Exception):
        pass

    class ConnectFailure(Exception):
        pass

    timeout_error = TimeoutErrorFromProvider("slow")
    connect_error = ConnectFailure("refused")
    permanent_error = RuntimeError("permanent")

    # Act
    timeout_result = _is_transient_llm_error(timeout_error)
    connect_result = _is_transient_llm_error(connect_error)
    permanent_result = _is_transient_llm_error(permanent_error)

    # Assert
    assert timeout_result is True
    assert connect_result is True
    assert permanent_result is False


def test_call_llm_json_validates_json_response(monkeypatch):
    # Arrange
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def chat(self, *args, **kwargs):
            return {
                "message": {
                    "content": json.dumps(
                        {
                            "file_name": "reqs.txt",
                            "requirements": [{"id": "REQ-001", "text": "The system shall log in users."}],
                        }
                    )
                }
            }

    monkeypatch.setattr(analyzer, "Client", FakeClient)

    # Act
    result = _call_llm_json("prompt", SegmentationResponse)

    # Assert
    assert result.file_name == "reqs.txt"
    assert result.requirements[0].id == "REQ-001"


def test_call_llm_json_accepts_response_object_with_message_content(monkeypatch):
    # Arrange
    class Message:
        content = json.dumps({"file_name": "object.txt", "requirements": []})

    class Response:
        message = Message()

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def chat(self, *args, **kwargs):
            return Response()

    monkeypatch.setattr(analyzer, "Client", FakeClient)

    # Act
    result = _call_llm_json("prompt", SegmentationResponse)

    # Assert
    assert result.file_name == "object.txt"


def test_call_llm_json_invalid_json_raises_response_error(monkeypatch):
    # Arrange
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def chat(self, *args, **kwargs):
            return {"message": {"content": "not json"}}

    monkeypatch.setattr(analyzer, "Client", FakeClient)

    # Act / Assert
    with pytest.raises(LLMResponseError):
        _call_llm_json("prompt", SegmentationResponse)


def test_call_llm_json_validation_error_raises_response_error(monkeypatch):
    # Arrange
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def chat(self, *args, **kwargs):
            return {"message": {"content": json.dumps({"file_name": "bad.txt"})}}

    monkeypatch.setattr(analyzer, "Client", FakeClient)

    # Act / Assert
    with pytest.raises(LLMResponseError):
        _call_llm_json("prompt", SegmentationResponse)


def test_call_llm_json_retries_transient_errors(monkeypatch):
    # Arrange
    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.calls = 0

        def chat(self, *args, **kwargs):
            self.calls += 1
            raise FakeHTTPError(503)

    monkeypatch.setattr(analyzer, "Client", FakeClient)
    monkeypatch.setattr(analyzer.time, "sleep", lambda _seconds: None)

    # Act / Assert
    with pytest.raises(LLMTransientError):
        _call_llm_json("prompt", SegmentationResponse)


def test_call_llm_json_reraises_non_transient_provider_errors(monkeypatch):
    # Arrange
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def chat(self, *args, **kwargs):
            raise RuntimeError("permanent failure")

    monkeypatch.setattr(analyzer, "Client", FakeClient)

    # Act / Assert
    with pytest.raises(RuntimeError, match="permanent failure"):
        _call_llm_json("prompt", SegmentationResponse)


def test_call_llm_json_rejects_missing_ollama_configuration(monkeypatch):
    # Arrange
    monkeypatch.setattr(analyzer.settings, "OLLAMA_BASE_URL", "")

    # Act / Assert
    with pytest.raises(LLMTransientError, match="OLLAMA_BASE_URL"):
        _call_llm_json("prompt", SegmentationResponse)
