# DefexHunter Backend

Multi-module monolith designed for microservice splitting.  
Built with **FastAPI · PostgreSQL · SQLAlchemy (async) · Alembic · GitHub OAuth2 · JWT**

---

## Project Structure

```
DefexHunter-Backend/
├── app/
│   ├── api/routes/         # API router registration
│   ├── core/               # Config, security helpers, dependencies
│   ├── db/                 # Async SQLAlchemy engine + session
│   └── main.py             # FastAPI app entry point
├── services/
│   └── auth/               # Auth domain (self-contained)
│       ├── models/         # SQLAlchemy User model
│       ├── repository/     # DB queries (user_repository)
│       ├── schemas/        # Pydantic request/response schemas
│       ├── service/        # Business logic (auth_service, github_service)
│       ├── routes/         # FastAPI route handlers
│       └── tests/          # Auth unit/integration tests
├── migrations/             # Alembic migration scripts
├── docker-compose.yml      # PostgreSQL container
├── requirements.txt
└── .env                    # Environment variables (never commit this)
```

---

## Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.11+ |
| Docker Desktop | latest |
| Git | any |

---

## 1 — Clone & Create Virtual Environment

```bash
git clone https://github.com/your-org/DefexHunter-Backend.git
cd DefexHunter-Backend

python -m venv venv

# Windows
venv\Scripts\activate

# macOS / Linux
source venv/bin/activate
```

---

## 2 — Install Dependencies

```bash
pip install -r requirements.txt
```

---

## 3 — Configure Environment Variables

Create a `.env` file in the project root:

```env
# ── Core ──
SECRET_KEY=your-super-secret-key-change-me

# ── Database ──
POSTGRES_SERVER=localhost
POSTGRES_PORT=5432
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres
POSTGRES_DB=defexhunter_db

# ── JWT ──
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=7
JWT_ALGORITHM=HS256

# ── GitHub OAuth ──
GITHUB_CLIENT_ID=your_github_client_id
GITHUB_CLIENT_SECRET=your_github_client_secret
GITHUB_REDIRECT_URI=http://localhost:8000/api/v1/auth/github/callback
GITHUB_CONNECT_REDIRECT_URI=http://localhost:8000/api/v1/auth/github/connect/callback

# ── Fernet key for encrypting stored GitHub tokens ──
# Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
FERNET_KEY=your_fernet_key_here

# ── CORS ──
BACKEND_CORS_ORIGINS=["http://localhost:5173"]

# ── Cookies ──
COOKIE_SECURE=False   # set True in production (HTTPS only)
```

### Generate a SECRET_KEY

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

### Generate a FERNET_KEY

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

---

## 4 — Register a GitHub OAuth App

> Required for GitHub login / signup / account linking.

1. Go to **https://github.com/settings/developers**
2. Click **OAuth Apps → New OAuth App**
3. Fill in:

| Field | Value |
|-------|-------|
| Application name | `DefexHunter Local` |
| Homepage URL | `http://localhost:8000` |
| Authorization callback URL | `http://localhost:8000/api/v1/auth/github/callback` |

4. Click **Register application**
5. Copy **Client ID** → paste into `.env` as `GITHUB_CLIENT_ID`
6. Click **Generate a new client secret** → paste into `.env` as `GITHUB_CLIENT_SECRET`

> ⚠️ For the **connect-GitHub** flow (linking GitHub to an existing email account), create a **second OAuth App** with callback URL:
> `http://localhost:8000/api/v1/auth/github/connect/callback`
> and use its credentials as `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` — or reuse the same app if you point both callbacks to the same app.

---

## 5 — Start the Database

Make sure **Docker Desktop is running**, then:

```bash
docker-compose up -d
```

Verify:

```bash
docker ps
# Should show: defexhunter_postgres   Up
```

---

## 6 — Run Database Migrations

```bash
alembic upgrade head
```

This creates the `users` table in your PostgreSQL database.

> To reset the database (wipe all data):
> ```bash
> docker exec -it defexhunter_postgres psql -U postgres -d defexhunter_db -c "TRUNCATE TABLE users RESTART IDENTITY CASCADE;"
> ```

---

## 7 — Start the Server

```bash
uvicorn app.main:app --reload
```

Server runs at: **http://localhost:8000**  
Swagger UI (interactive docs): **http://localhost:8000/api/v1/docs**

---

## 9 — Testing the "Connect GitHub" Endpoint (Postman)

The `/github/connect` endpoint requires the user to **already be logged in**.  
The server accepts the access token in **two ways** — use whichever is easier:

| Method | How |
|--------|-----|
| Cookie | Browser sets it automatically after login |
| **Authorization header** | `Authorization: Bearer <access_token>` ← easier in Postman |

### Step-by-step in Postman

**Step 1 — Sign up or log in to get an access token**

`POST http://localhost:8000/api/v1/auth/signup/email`
```json
{
  "email": "you@example.com",
  "password": "StrongPass1!"
}
```
The response body contains:
```json
{
  "access_token": "eyJhbGciOi...",
  "refresh_token": "eyJhbGciOi...",
  "token_type": "bearer"
}
```
Copy the `access_token` value.

---

**Step 2 — Open a browser and start the connect flow**

With the server running, open your browser and go to:
```
http://localhost:8000/api/v1/auth/github/connect
```

> ⚠️ This endpoint checks for your cookie. Since the browser does not have the cookie yet (you signed up in Postman), use the URL approach below instead.

**Alternative — trigger connect via Postman with Bearer token**

In Postman, set up a **GET** request:
```
GET http://localhost:8000/api/v1/auth/github/connect
```
Under **Headers**, add:
```
Authorization: Bearer eyJhbGciOi...   ← paste your access_token here
```
Send the request — you will get a `302` redirect response.  
Copy the `Location` header URL from the response and **paste it into your browser**.

---

**Step 3 — Authorize on GitHub**

Paste the GitHub authorization URL from Step 2 into your browser.  
Click **Authorize** on GitHub.  
GitHub redirects back to:
```
http://localhost:8000/api/v1/auth/github/connect/callback?code=abc123
```
Copy the `code` value from the URL bar.

---

**Step 4 — Call the connect callback in Postman**

`GET http://localhost:8000/api/v1/auth/github/connect/callback?code=abc123`

Under **Headers**, add:
```
Authorization: Bearer eyJhbGciOi...   ← same access_token from Step 1
```

**Expected response:**
```json
{
  "id": "...",
  "email": "you@example.com",
  "role": "USER",
  "github_id": 12345678,
  "created_at": "..."
}
```
`github_id` is now populated → GitHub is linked to your account ✅

---

## 8 — Testing GitHub Authorization

### Option A — Browser (Recommended for OAuth)

1. Make sure the server is running
2. Open your browser and navigate to:
   ```
   http://localhost:8000/api/v1/auth/github
   ```
3. You will be redirected to GitHub → click **Authorize**
4. GitHub redirects back to your callback URL
5. You receive a JSON response with your user data ✅

> ℹ️ **The green button says "Authorize \<owner-username\>"** — this always shows the GitHub account that **owns the OAuth App**, not the user authorizing it. This is GitHub's standard UI and is completely normal.

### GitHub OAuth Scopes Requested

| Scope | Why |
|-------|-----|
| `read:user` | Read basic profile info (id, username, avatar) |
| `user:email` | Read verified primary email address |
| `repo` | Read/write access to repositories — needed to fetch code for analysis |

### Option B — Postman

GitHub OAuth requires browser redirects, so use this hybrid approach:

1. Open a browser → go to `http://localhost:8000/api/v1/auth/github`
2. Authorize on GitHub
3. After redirect, copy the `code` value from the browser URL bar:
   ```
   http://localhost:8000/api/v1/auth/github/callback?code=<THIS_VALUE>
   ```
4. In Postman, make a **GET** request:
   ```
   GET http://localhost:8000/api/v1/auth/github/callback?code=<paste_code_here>
   ```

> ⚠️ The `code` expires in ~10 minutes and can only be used **once**.

---

## API Endpoints

### Auth

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `POST` | `/api/v1/auth/signup/email` | ❌ | Register with email + password |
| `POST` | `/api/v1/auth/login/email` | ❌ | Login with email + password |
| `GET` | `/api/v1/auth/github` | ❌ | Start GitHub OAuth (signup or login) |
| `GET` | `/api/v1/auth/github/callback` | ❌ | GitHub OAuth callback |
| `GET` | `/api/v1/auth/github/connect` | ✅ | Connect GitHub to existing email account |
| `GET` | `/api/v1/auth/github/connect/callback` | ✅ | GitHub connect callback |
| `POST` | `/api/v1/auth/refresh` | ✅ cookie | Refresh access token |
| `POST` | `/api/v1/auth/logout` | ❌ | Logout (clear cookies) |
| `GET` | `/api/v1/auth/me` | ✅ | Get current authenticated user |

### Health

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/health` | Server health check |

---

## Authentication Scenarios

| # | Scenario | Endpoint | Result |
|---|----------|----------|--------|
| 1 | Email signup — new user | `POST /signup/email` | `201` user created |
| 2 | Email signup — duplicate email | `POST /signup/email` | `409` conflict |
| 3 | GitHub signup — first time | `GET /github/callback` | `200` user created |
| 4 | GitHub signup — email already exists | `GET /github/callback` | `200` accounts linked |
| 5 | GitHub signup — no verified email | `GET /github/callback` | `400` error |
| 6 | Email login — correct credentials | `POST /login/email` | `200` success |
| 7 | Email login — wrong credentials | `POST /login/email` | `401` unauthorized |
| 8 | GitHub login — existing GitHub user | `GET /github/callback` | `200` success |
| 9 | GitHub login — links to email account | `GET /github/callback` | `200` accounts linked |
| 10 | GitHub-only user tries email login | `POST /login/email` | `400` use GitHub |
| 11 | Connect GitHub to email account | `GET /github/connect` | redirects to GitHub |

---

## Roles

| Role | Permissions |
|------|------------|
| `USER` | Access own data, connect GitHub, analyze own repositories |
| `ADMIN` | View all users, promote/demote roles, system metrics |

> Admins are created manually — the role cannot be selected at signup.

---

## Development Commands

```bash
# Create a new migration after model changes
alembic revision --autogenerate -m "description"

# Apply migrations
alembic upgrade head

# Rollback one migration
alembic downgrade -1

# Wipe and recreate DB
docker-compose down -v
docker-compose up -d
alembic upgrade head
```
