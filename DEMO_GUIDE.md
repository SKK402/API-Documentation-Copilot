# Live Demonstration Guide — API Documentation Copilot

**Target Demo Duration:** 5–7 Minutes  
**Target Audience:** Engineering Leads, Architects, Security & Product Teams  

---

## Preparation (1 Minute Before Demo)
1. Ensure the backend and frontend are running:
   - Frontend: `http://localhost:3000` (or `http://localhost:5173`)
   - Backend API Docs: `http://localhost:8000/docs`
2. Open the browser to `http://localhost:3000/login`.

---

## Demonstration Script

### Step 1: Authentication & Role-Based Access (0:00 – 0:45)
- **Action:**
  - Login with the default administrator credentials:
    - **Email:** `admin@copilot.test` (or `system@api-copilot.internal`)
    - **Password:** `AdminSecret123!`
- **Narration:**
  > *"API Documentation Copilot features strict role-based access control and workspace isolation. Admins manage repositories and platform-wide observability, while engineers are confined to their team's repositories."*
- **Key Visual:** Dashboard appears showing Real-time PostgreSQL Analytics: total repositories, function counts, documentation coverage %, and active staleness flags.

---

### Step 2: Repository Registration & Git Ingestion (0:45 – 1:30)
- **Action:**
  - Click **Repositories** in the sidebar.
  - Click **Add Repository**.
  - Enter:
    - **Name:** `core-billing-service`
    - **Git URL:** `https://github.com/example/core-billing-service.git` (or select an existing repository).
  - Click **Register & Scan**.
- **Narration:**
  > *"The platform validates Git URLs to prevent command injection, checks repository quotas (max 500MB), and initiates a background scanning job with real-time state tracking."*
- **Key Visual:** Status badge transitions from `PENDING` $\rightarrow$ `RUNNING` $\rightarrow$ `READY`.

---

### Step 3: AST Parsing & Fact Extraction (1:30 – 2:15)
- **Action:**
  - Click on the newly scanned repository.
  - Open the **Functions** tab.
  - Click on a parsed function (e.g., `calculate_prorated_charge`).
- **Narration:**
  > *"Instead of sending raw source code blindly to an LLM, our Tree-Sitter AST parser extracts deterministic ground-truth facts: exact parameter names, type annotations, default values, return types, and call relationships. This eliminates syntactic hallucination before documentation generation even starts."*
- **Key Visual:** Function detail view displaying AST facts side-by-side with code line references.

---

### Step 4: Grounded Documentation Generation (2:15 – 3:15)
- **Action:**
  - On the function detail page, click **Generate Documentation**.
- **Narration:**
  > *"The documentation engine passes extracted facts into a strictly constrained schema. Notice the response format: function summary, typed parameter table, return type breakdown, and exceptions."*
- **Key Visual:** Markdown documentation renders with formatted tables, badges, and code blocks.

---

### Step 5: Adversarial Critic Verification (3:15 – 4:00)
- **Action:**
  - Scroll down to the **Critic Audit Findings** section on the Function Detail page.
- **Narration:**
  > *"Every generated doc is subjected to an independent, adversarial Critic. The Critic compares each claim against the AST facts. If an LLM fabricates a parameter or invents an unsupported exception, the Critic flags it, downgrades the confidence to LOW, and blocks automated approval."*
- **Key Visual:** Green `HIGH CONFIDENCE` badge with `0 Unsupported Claims` (or alert badge showing flagged hallucinations).

---

### Step 6: Codebase Semantic RAG & Grounded Q&A (4:00 – 4:45)
- **Action:**
  - Click **Q&A Workspace** in the sidebar.
  - Select repository `core-billing-service`.
  - Type query: *"How do we calculate tax on recurring invoices?"*
  - Click **Ask Copilot**.
- **Narration:**
  > *"Our RAG pipeline chunks code at the exact function boundary—never arbitrary 500-token cutoffs that slice logic in half. Every answer contains clickable file and line citations. If no code supports the answer, the copilot explicitly declines rather than guessing."*
- **Key Visual:** Generated grounded answer accompanied by clickable citation cards: `billing/tax.py:14-38`.

---

### Step 7: Signature Mutation & Staleness Detection (4:45 – 5:45)
- **Action:**
  - Navigate to **Dashboard** $\rightarrow$ **Active Staleness Flags**.
  - Show a flagged function where a parameter was added:
    - *Old:* `charge(token: str) -> bool`
    - *New:* `charge(token: str, currency: str = 'USD') -> bool`
- **Narration:**
  > *"When code is modified, our AST hash detector catches 9 distinct mutation types: parameter additions, deletions, renames, type changes, and default values. Formatting and whitespace edits are ignored. Stale documentation is immediately locked from approval until regenerated."*
- **Key Visual:** Side-by-side diff showing previous vs updated signature, with a one-click **Regenerate Documentation** button.

---

### Step 8: Stage 11 Team Tracking & Developer Attribution (5:45 – 7:00)
- **Action:**
  - Click **Team Activity** in the sidebar.
  - Show the team breakdown chart (e.g., `Payments Team`, `Platform Core`).
  - Click on a recent change event to open **Change Detail**.
- **Narration:**
  > *"Stage 11 introduces repository intelligence and developer attribution. When a PR or push webhook arrives, the copilot resolves the responsible team using CODEOWNERS and GitHub membership, tracks exactly which functions changed, checks documentation staleness, and records PR reviews—giving engineering leads complete visibility into API health by team."*
- **Key Visual:**
  - Team Activity dashboard showing change velocity by team.
  - Change Detail page showing commit author, resolved team attribution (`Payments Squad`), list of changed functions, and staleness impact.

---

## Quick Q&A Cheat Sheet for Presenters

- **Q: Does this require sending our codebase to third-party clouds?**  
  *A: No. The AST parser, vector database (ChromaDB), and relational store (PostgreSQL) run on-premise in Docker. For LLMs, you can point to Azure OpenAI or self-hosted models.*
- **Q: How does it avoid hallucinated parameters?**  
  *A: By using AST fact extraction before generation, and a separate Critic verification stage after generation.*
- **Q: What happens if a developer just reformats a file?**  
  *A: AST canonicalization produces identical signature hashes, so whitespace, comment, and formatting changes never trigger false staleness flags.*
