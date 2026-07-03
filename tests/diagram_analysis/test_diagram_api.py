import pytest


@pytest.mark.asyncio
async def test_diagram_supported_formats_endpoint(client):
    response = await client.get("/api/v1/diagram-validation/supported")

    assert response.status_code == 200
    body = response.json()
    assert {"plantuml", "mermaid", "xmi"}.issubset(set(body["formats"]))
    assert {"class", "sequence", "activity", "usecase"}.issubset(set(body["types"]))
    assert body["combinations"]


@pytest.mark.asyncio
async def test_diagram_validation_rejects_non_txt_upload(client):
    response = await client.post(
        "/api/v1/diagram-validation/validate",
        files={"diagram_file": ("diagram.png", b"not diagram text", "image/png")},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"].startswith("Invalid file type")


@pytest.mark.asyncio
async def test_diagram_validation_rejects_invalid_manual_format(client):
    response = await client.post(
        "/api/v1/diagram-validation/validate",
        data={"format": "unknown", "diagram_type": "class"},
        files={
            "diagram_file": (
                "diagram.txt",
                b"classDiagram\nclass User\n",
                "text/plain",
            )
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"]["detected_format"] == "unknown"
    assert "Invalid format" in response.json()["detail"]["error"]


@pytest.mark.asyncio
async def test_mermaid_usecase_is_auto_detected(client):
    response = await client.post(
        "/api/v1/diagram-validation/validate",
        files={
            "diagram_file": (
                "usecase.txt",
                b"useCaseDiagram\nactor Customer\nusecase SignIn\nCustomer --> SignIn\n",
                "text/plain",
            )
        },
    )

    assert response.status_code == 200
    assert response.json()["detected_format"] == "mermaid"
    assert response.json()["detected_type"] == "usecase"
