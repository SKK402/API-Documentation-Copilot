# API Documentation Copilot

API Documentation Copilot is an AI-driven, deterministic developer tool that scans Python codebases using Tree-Sitter AST, indexes function facts into persistent vector storage (ChromaDB), generates verified technical documentation with automated hallucination checks, and provides source-cited semantic Q&A.

---

## 🏛 Architecture Overview

```
                                 ┌───────────────────────┐
                                 │   React + Tailwind    │
                                 │   Frontend (Port 3000)│
                                 └───────────┬───────────┘
                                             │ HTTP / JSON
                                             ▼
┌──────────────────┐             ┌───────────────────────┐             ┌─────────────────────┐
│   PostgreSQL 15  │ ◄────────── │  FastAPI Backend 3.11 │ ──────────► │  ChromaDB (v0.4.24) │
│ (Relational Data)│             │      (Port 8000)      │             │  (Persistent Store) │
└──────────────────┘             └───────────┬───────────┘             └─────────────────────┘
                                             │
                                             ▼
                                 ┌───────────────────────┐
                                 │ Tree-Sitter AST Parser│
                                 │  (Signature Hashes)   │
                                 └───────────────────────┘
```

- **Backend**: Python 3.11, FastAPI, SQLAlchemy 2.0 (async), Alembic, Pydantic v2.
- **Relational Storage**: PostgreSQL 15 (Users, Repositories, Functions, Generated Docs, Critic Findings, Q&A).
- **Vector Storage**: ChromaDB with persistent volume storage for semantic retrieval.
- **Frontend**: React 18, Vite, Tailwind CSS, Axios with JWT interceptors, React Router v6, Zustand.
- **Reverse Proxy**: Nginx 1.25 routing `/api`, `/health`, `/docs` to backend and `/` to frontend.

---

## 📁 Project Structure

```
├── .github/
│   ├── scripts/                # CI staleness check utilities
│   └── workflows/              # GitHub Actions CI pipelines
├── backend/
│   ├── alembic/                # Database migrations & versions
│   │   ├── versions/           # Migration scripts
│   │   ├── env.py              # Migration configuration
│   │   └── script.py.mako
│   ├── app/
│   │   ├── api/v1/             # REST endpoints (health, auth, repos, qa, jobs)
│   │   ├── core/               # Configuration, security, logging
│   │   ├── db/                 # Base declarative, async session, repositories
│   │   ├── models/orm/         # SQLAlchemy ORM entities
│   │   ├── schemas/            # Pydantic validation & transfer models
│   │   ├── services/           # AST parser, ChromaDB service
│   │   └── main.py             # FastAPI entrypoint, CORS, lifespan
│   ├── tests/                  # Pytest test suite (health, AST, config, security)
│   ├── alembic.ini             # Alembic INI settings
│   ├── Dockerfile              # Python 3.11 container definition
│   └── requirements.txt        # Backend dependencies
├── frontend/
│   ├── public/                 # Static assets
│   ├── src/
│   │   ├── api/                # Axios client with JWT interceptor
│   │   ├── components/         # Layout (Sidebar, Header), shared UI
│   │   ├── hooks/              # Custom React hooks (useRepositories, useFunctions, useQA)
│   │   ├── pages/              # Dashboard, Repositories, Functions, Q&A, Login
│   │   ├── services/           # API service modules
│   │   ├── store/              # Zustand state stores
│   │   ├── App.jsx             # React Router hierarchy
│   │   └── main.jsx            # React root mount
│   ├── Dockerfile              # Multi-stage Node builder + Nginx image
│   └── package.json            # Frontend dependencies and scripts
├── eval/                       # Accuracy & hallucination evaluation harness
├── nginx/                      # Root reverse proxy configuration
├── docker-compose.yml          # Container orchestration
├── .env.example                # Sample environment variables
├── .env                        # Local environment variables
└── README.md                   # Documentation
```

---

## 🚀 Quick Start (Docker Compose)

The fastest way to spin up the entire stack:

```bash
# 1. Clone repository and navigate to root
cd api-doc-copilot

# 2. Configure environment file
cp .env.example .env

# 3. Start all services in the background
docker compose up -d --build

# 4. Apply database migrations
docker compose exec backend alembic upgrade head
```

### Service URLs:
- **Web Frontend**: [http://localhost:3000](http://localhost:3000) (or via Nginx on [http://localhost:80](http://localhost:80))
- **Backend API Docs (Swagger)**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **Health Check Endpoint**: [http://localhost:8000/health](http://localhost:8000/health)
- **ChromaDB Endpoint**: [http://localhost:8001](http://localhost:8001)

---

## 🛠 Local Development Setup (Manual)

### 1. Prerequisites
- Python 3.11+
- Node.js 20+ & npm
- PostgreSQL 15+ running on port 5432
- ChromaDB running or using fallback persistent local storage

### 2. Backend Setup
```bash
cd backend

# Create and activate virtual environment
python -m venv venv
# Linux/macOS:
source venv/bin/activate
# Windows PowerShell:
.\venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Run database migrations
alembic upgrade head

# Start FastAPI server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 3. Frontend Setup
```bash
cd frontend

# Install packages
npm install

# Start Vite development server
npm run dev
```
Open [http://localhost:5173](http://localhost:5173) in your browser.

---

## 🩺 Health Check Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/health` | `GET` | Root health check verifying API, PostgreSQL, and ChromaDB |
| `/api/v1/health` | `GET` | API-prefixed health check with latency metrics |
| `/` | `GET` | Application metadata and documentation links |

### Example Health Check Response:
```json
{
  "status": "healthy",
  "environment": "development",
  "version": "1.0.0",
  "database": "connected",
  "chromadb": "connected",
  "components": {
    "database": { "status": "up", "latency_ms": 1.2 },
    "chromadb": { "status": "up", "mode": "HttpClient" }
  }
}
```

---

## 🧪 Testing

Run backend unit and integration tests:

```bash
cd backend
pytest tests/ -v --cov=app --cov-report=term-missing
```

Run frontend build verification:

```bash
cd frontend
npm run build
```

---

## 🔒 Security & CORS

- Local CORS is configured in `backend/app/core/config.py` via `CORS_ORIGINS`:
  - `http://localhost:3000`
  - `http://localhost:5173`
  - `http://localhost:80`
- Authentication relies on standard OAuth2 Bearer JWT tokens with SHA-256 HMAC and bcrypt password hashing.
- No secrets or credentials are hardcoded; all configuration is driven by `.env`.
