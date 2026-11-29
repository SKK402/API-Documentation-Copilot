# Deployment Guide — API Documentation Copilot

This guide provides instructions for deploying **API Documentation Copilot** in local development, containerized staging, and production environments.

---

## 1. Architecture & Services Overview

The application comprises five core cooperating services:

```
                  ┌────────────────────────────────────────┐
                  │           Clients / Browser            │
                  └───────────────────┬────────────────────┘
                                      │ Port 80
                                      ▼
                        ┌───────────────────────────┐
                        │    Nginx Reverse Proxy    │
                        └───┬───────────────────┬───┘
               /api, /docs, │                   │ /
              /health       ▼                   ▼
            ┌─────────────────────┐   ┌─────────────────────┐
            │   FastAPI Backend   │   │   React Frontend    │
            │     (Port 8000)     │   │     (Port 3000)     │
            └──────┬────────┬─────┘   └─────────────────────┘
                   │        │
                   ▼        ▼
       ┌──────────────┐  ┌──────────────────┐
       │  PostgreSQL  │  │ ChromaDB Vector  │
       │ (Port 5432)  │  │   (Port 8000)    │
       └──────────────┘  └──────────────────┘
```

1. **Nginx** (`nginx:alpine`): Reverse proxy routing `/api`, `/docs`, and `/health` to the backend, and all other traffic to the frontend.
2. **FastAPI Backend** (Python 3.11): REST API, AST parsing engine, LLM client, critic validation, and background job orchestration.
3. **React Frontend** (Node 20 / Vite): Single-page React application with Tailwind CSS, Lucide icons, and Zustand store.
4. **PostgreSQL** (`postgres:15-alpine`): Primary relational data store for repositories, functions, documentation, change events, teams, and user auth.
5. **ChromaDB** (`chromadb/chroma:0.4.24`): Vector database storing code chunk embeddings for codebase semantic RAG and citation retrieval.

---

## 2. Environment Configuration

Copy the example environment template:
```powershell
Copy-Item .env.example .env
```

### 2.1 Configuration Matrix

| Variable | Required in Production? | Default / Example Value | Purpose & Security Notes |
| :--- | :---: | :--- | :--- |
| `POSTGRES_PASSWORD` | **YES** | `postgres` (change for prod) | PostgreSQL database password. |
| `DATABASE_URL` | **YES** | `postgresql+asyncpg://postgres:secret@db:5432/api_copilot` | Async SQLAlchemy database connection string. |
| `SYNC_DATABASE_URL` | **YES** | `postgresql://postgres:secret@db:5432/api_copilot` | Sync SQLAlchemy connection string for Alembic migrations. |
| `SECRET_KEY` | **YES** | `openssl rand -hex 32` | Cryptographic key for signing JWT auth tokens. Never use default in prod. |
| `FERNET_KEY` | Optional | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` | Symmetric encryption for sensitive tokens at rest. |
| `LLM_PROVIDER` | **YES** | `anthropic` or `openai` | Model provider for documentation generation. |
| `LLM_MODEL` | **YES** | `claude-3-5-sonnet-20241022` | Specific model identifier to call. |
| `ANTHROPIC_API_KEY` | Conditional | `sk-ant-api03-...` | Required if `LLM_PROVIDER=anthropic`. Never commit to Git. |
| `OPENAI_API_KEY` | Conditional | `sk-...` | Required if `LLM_PROVIDER=openai`. Never commit to Git. |
| `GITHUB_TOKEN` | Recommended | `ghp_...` | Enables live PR comments, team attribution lookups, and avoids 60 req/hr rate limit. |
| `GITHUB_WEBHOOK_SECRET` | Recommended | Random 32+ char hex | Verifies HMAC-SHA256 signatures of inbound GitHub webhook payloads. |
| `ENVIRONMENT` | **YES** | `production` (or `development`) | Toggles strict error masking, secure cookies, and telemetry. |
| `CORS_ORIGINS` | **YES** | `["https://copilot.company.com"]` | JSON array of permitted browser origins. |
| `CHROMADB_HOST` | **YES** | `chromadb` (Docker) or `localhost` | Hostname of the ChromaDB service. |
| `CHROMADB_PORT` | **YES** | `8000` (Docker) or `8001` | Port of the ChromaDB service. |

> [!CAUTION]
> **Secret Hygiene:** Never print, log, or commit `.env` to Git. The `.gitignore` includes `.env`, `.venv`, `dist`, and `chroma_data`.

---

## 3. Database Migrations

Database schema versioning is managed via **Alembic**.

### Run Migrations Against PostgreSQL:
```powershell
# Set environment variables for Alembic
$env:PYTHONPATH = "backend"
$env:SYNC_DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/api_copilot"

# Upgrade database to latest revision (including Stage 11 team tracking)
backend\.venv\Scripts\alembic -c backend/alembic.ini upgrade head
```

### Alembic Migration History:
1. `0001_initial_schema.py`: Repositories, functions, generated_docs, critic_findings, staleness_flags, users.
2. `0002_team_tracking_attribution.py`: Teams, team_memberships, change_events, changed_files, function_changes, change_attributions, pull_request_reviews.

---

## 4. Docker Deployment (Recommended for Production)

### 4.1 Prerequisites
- Docker Engine 24.0+ / Docker Desktop 4.20+ with Linux containers enabled.
- Docker Compose v2.20+.

### 4.2 Start All Services (PowerShell)
```powershell
# Build and start all 5 containers in detached mode
docker compose up -d --build

# Verify container statuses and healthchecks
docker compose ps

# Inspect combined logs
docker compose logs -f

# Inspect specific service logs
docker compose logs -f backend
docker compose logs -f frontend
```

### 4.3 Container Health Verification
Each container defines automated health probes:
- **`db`**: `pg_isready -U postgres` (every 10s).
- **`chromadb`**: Heartbeat check against `http://localhost:8000/api/v1/heartbeat` (every 10s).
- **`backend`**: `curl -f http://localhost:8000/health` (every 15s).
- **`frontend`**: Nginx proxy health.

### 4.4 Persistent Storage Volumes
The following Docker named volumes survive container restarts:
- `postgres_data`: Persists PostgreSQL relational tables and indexes (`/var/lib/postgresql/data`).
- `chroma_data`: Persists vector index and embeddings (`/chroma/chroma`).
- `workspaces_data`: Persists temporary cloned Git repositories and AST parse caches (`/tmp/api_copilot_workspaces`).

### 4.5 Stop and Restart Application
```powershell
# Stop all services gracefully without deleting data
docker compose stop

# Restart services
docker compose start

# Full teardown preserving persistent volumes
docker compose down

# Full teardown INCLUDING volume removal (WARNING: Destructive)
docker compose down -v
```

---

## 5. Local Setup Without Docker (Development Mode)

If running directly on a Windows/macOS/Linux host:

### 5.1 Backend Setup
```powershell
# Navigate to backend
cd backend

# Create and activate virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Start local FastAPI server
$env:PYTHONPATH = "."
$env:ENVIRONMENT = "development"
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 5.2 Frontend Setup
```powershell
# Navigate to frontend
cd frontend

# Install npm dependencies
npm install

# Start Vite development server
npm run dev
# App will be accessible at http://localhost:5173
```

---

## 6. Production CORS Configuration

In production, cross-origin requests must be restricted to your domain:
1. In `.env`, set:
   ```env
   CORS_ORIGINS=["https://copilot.yourdomain.com"]
   ```
2. The FastAPI backend validates CORS origins upon startup and rejects unlisted headers with HTTP 403.
3. The Nginx reverse proxy forwards `X-Forwarded-For` and `Host` headers transparently.

---

## 7. Operational Troubleshooting

| Symptom | Diagnostic Step | Remediation |
| :--- | :--- | :--- |
| Backend startup fails with `ConnectionRefusedError` (DB) | `docker compose logs db` | Ensure PostgreSQL container has finished initializing and health is `healthy`. |
| ChromaDB returns `disconnected` on `/health` | `curl http://localhost:8001/api/v1/heartbeat` | Check ChromaDB container memory limits; default is 1GB RAM minimum. |
| Inbound GitHub Webhook returns `401 Unauthorized` | Inspect `X-Hub-Signature-256` | Ensure `GITHUB_WEBHOOK_SECRET` matches the secret configured in GitHub repo settings. |
| Vite build reports `EPERM` on Windows sandbox | Re-run `npm run build` | Transient file lock on temporary `.mjs` config bundle; rerun outside restrictive sandbox. |
| Rate limit exceeded on GitHub API | Run `python scripts/verify_live_github.py` | Add a valid `GITHUB_TOKEN` to unlock 5,000 req/hr rate limit. |
