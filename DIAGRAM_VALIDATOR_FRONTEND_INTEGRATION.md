# Diagram Validator Frontend Integration (React)

This guide explains how the frontend should integrate with the Diagram Validation Service (DVS) in this backend.

## 1) Base URL and route prefix

Use the main API host and include API v1 prefix:

- Base host: `http://localhost:8000`
- API prefix: `/api/v1`
- DVS prefix: `/diagram-validation`

Final DVS base path:

- `http://localhost:8000/api/v1/diagram-validation`

## 2) Endpoints

### A) Validate Diagram

- Method: `POST`
- URL: `/api/v1/diagram-validation/validate`
- Auth: optional in current collection (Bearer can be sent if your app enforces auth globally)
- Content-Type: `application/json`

Request body:

```json
{
  "diagram_content": "@startuml\nclass User {\n  +id: int\n  +name: string\n}\n@enduml",
  "diagram_name": "user_class_diagram",
  "format": "plantuml",
  "diagram_type": "class"
}
```

Notes:

- `diagram_content` is required.
- `format` and `diagram_type` are optional. If omitted, backend auto-detects.
- If detection fails, response is still `200` with `detection_successful: false` and `error` fields.

Key response fields:

- `detection_successful` (boolean)
- `detected_format`, `detected_type`
- `summary` (violations counts, defect/risk scoring)
- `violations[]` (id, severity, category, element, description, suggestion)
- `metrics` (complexity metrics)
- `error`, `suggestion` (present when detection/validation fails)

### B) Get Supported Formats

- Method: `GET`
- URL: `/api/v1/diagram-validation/supported`

Response shape:

```json
{
  "formats": ["plantuml", "mermaid", "xmi"],
  "types": ["class", "sequence", "activity", "usecase"],
  "combinations": [{ "diagram_type": "class", "format": "plantuml" }]
}
```

Use this endpoint to populate frontend dropdowns and to validate user selections before submit.

### C) Service Health

- Method: `GET`
- URL: `/api/v1/diagram-validation/health`

Expected:

```json
{
  "status": "healthy",
  "service": "diagram-validation",
  "version": "1.0.0"
}
```

## 3) Recommended React integration pattern

Create one client module, for example `src/services/diagramValidationApi.ts`.

```ts
const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
const DVS_BASE = `${API_BASE}/api/v1/diagram-validation`;

type ValidateReq = {
  diagram_content: string;
  diagram_name?: string;
  format?: "plantuml" | "mermaid" | "xmi";
  diagram_type?: "class" | "sequence" | "activity" | "usecase";
};

export async function validateDiagram(payload: ValidateReq, token?: string) {
  const res = await fetch(`${DVS_BASE}/validate`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {})
    },
    body: JSON.stringify(payload)
  });

  if (!res.ok) {
    throw new Error(`Validate failed (${res.status})`);
  }
  return res.json();
}

export async function getSupportedFormats(token?: string) {
  const res = await fetch(`${DVS_BASE}/supported`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {}
  });
  if (!res.ok) throw new Error(`Supported failed (${res.status})`);
  return res.json();
}

export async function getDiagramValidationHealth() {
  const res = await fetch(`${DVS_BASE}/health`);
  if (!res.ok) throw new Error(`Health failed (${res.status})`);
  return res.json();
}
```

## 4) UI flow (recommended)

1. On page load, call `/supported` and store `formats/types/combinations`.
2. Let user paste diagram text and optional format/type.
3. Call `/validate` on submit.
4. If `detection_successful === false`, render `error` + `suggestion` as user guidance.
5. If `detection_successful === true`, render:
   - Summary cards (`total_violations`, `high/medium/low`, `defect_score`, `risk_level`, `confidence`)
   - Violations table
   - Metrics panel

## 5) Frontend error handling rules

Handle these separately:

- Network/API failure (non-2xx): show generic API error state.
- Success with `detection_successful: false`: show domain-level validation feedback (`error` and `suggestion`).
- Empty or short content: block submit in UI before calling API.

## 6) Env values for frontend

Set frontend env (example for Vite):

- `VITE_API_BASE_URL=http://localhost:8000`

Do not hardcode `127.0.0.1` in one place and `localhost` in another. Keep one consistent base URL.

## 7) Quick manual checks

- `GET http://localhost:8000/api/v1/diagram-validation/health`
- `GET http://localhost:8000/api/v1/diagram-validation/supported`
- `POST http://localhost:8000/api/v1/diagram-validation/validate`

If these work in Postman but fail in frontend, the issue is usually base URL mismatch, missing `/api/v1`, or CORS origin not whitelisted.

