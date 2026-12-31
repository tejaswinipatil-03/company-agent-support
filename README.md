# Enterprise Support AI Agent

An internal enterprise support assistant that answers policy questions from role-restricted PDFs with document and page citations, raises support tickets, and handles leave requests with human approver sign-off.

---

## Key Features

- **Role-Based Access Control (RBAC)**: `employee`, `approver`, and `admin` roles enforced on the server before document retrieval.
- **Grounded RAG with Citations**: Extracts text-based PDFs, chunks within `all-MiniLM-L6-v2`'s 256-token limit, indexes in ChromaDB, and answers via Gemini with `[document_name, page]` citations or `"I don't know."` when no evidence is found.
- **LangGraph Agent & MCP Tools**: Classifies messages (`question`, `ticket`, `leave`, `out_of_scope`), stores multi-turn drafts in MySQL (`chat_drafts`), and executes ticket/leave operations through an internal MCP server with server-injected identity.
- **Server-Side Confirmations & Row-Locked Approvals**: Single-use expiring `pending_actions` with atomic MySQL transactions and `SELECT ... FOR UPDATE` row locking to prevent duplicate tickets, overbooked leave, or double-approvals.
- **Rate Limiting & Production Hardening**: Per-IP and per-email login limits, per-user chat limits, Caddy automatic HTTPS, security headers, disabled API docs in production, and startup secret validation.

---

## Architecture

```mermaid
flowchart LR
    U["Browser / Client"] -->|":80 / :443 HTTPS"| C["Caddy (Prod Proxy)"]
    C -->|"edge_net"| N["Nginx (React SPA + /api)"]
    U -.->|":8080 (Local Dev)"| N
    N -->|"app_net"| B["FastAPI + LangGraph + MCP"]
    B -->|"db_net"| M["MySQL 8"]
    B -->|"db_net"| V["ChromaDB"]
    B -->|"egress_net"| G["Gemini API"]
```

---

## User Roles

| Role | Capabilities |
| :--- | :--- |
| **`employee`** | Ask policy questions (permitted docs only), raise/track own tickets, request/track own leave |
| **`approver`** | All `employee` actions + approve or reject other users' pending leave requests (cannot approve own requests) |
| **`admin`** | Upload text-based PDFs with allowed roles, create users, view uploaded documents, ask questions on `admin`-permitted docs |

---

## Local Development Setup

1. Create `.env` from the template and set your `GEMINI_API_KEY` and passwords:
   ```bash
   cp .env.example .env
   ```
2. Build and start all services:
   ```bash
   docker compose up --build
   ```
3. Open `http://localhost:8080` in your browser (Swagger API docs: `http://localhost:8080/api/docs`).

---

## Production Setup (`docker-compose.prod.yml`)

1. Create `.env.prod` from `.env.prod.example` with strong secrets (`JWT_SECRET >= 32` chars, passwords `>= 12` chars), your `DOMAIN`, `CORS_ORIGINS=https://<your-domain>`, and `GEMINI_API_KEY`:
   ```bash
   cp .env.prod.example .env.prod
   ```
2. Start the production stack (exposes only ports `80` and `443` via Caddy; MySQL, ChromaDB, and backend are private, and `/api/docs` is disabled):
   ```bash
   docker compose -p support-prod -f docker-compose.prod.yml --env-file .env.prod up -d --build
   ```

---

## Running Tests

Run the automated `pytest` suite (uses isolated SQLite/ChromaDB and a separate `company_support_test` MySQL database for concurrency tests, with Gemini mocked):

```bash
docker compose run --rm backend pytest -v
```

Latest test run: **`50 passed`** (auth, RBAC, upload validation & rollback, RAG citations, hybrid search, scorer, MCP tools, LangGraph confirmations, row-locked approvals, rate limiting, and production secret validation).

---

## Backup & Restore

- **Backup** (pauses writes briefly so MySQL, ChromaDB, and uploaded files stay consistent; stores archives outside the repo):
  ```bash
  python scripts/backup.py --project support-prod --compose-file docker-compose.prod.yml --env-file .env.prod
  ```
- **Restore** (prompts for `RESTORE` confirmation before overwriting target data):
  ```bash
  python scripts/restore.py --backup-path <path-to-backup-folder> --project support-prod --compose-file docker-compose.prod.yml --env-file .env.prod
  ```

---

## Screenshots

- Login Page: `![Login Page](docs/screenshots/login.png)` *(placeholder)*
- Chat & Confirmations: `![Chat Page](docs/screenshots/chat.png)` *(placeholder)*
- Admin PDF Upload: `![Upload Page](docs/screenshots/upload.png)` *(placeholder)*
- Approver Queue: `![Approvals Page](docs/screenshots/approvals.png)` *(placeholder)*

---

## Evaluation Results (Synthetic Data)

All evaluations used **synthetic, made-up company policy PDFs** (`eval/docs/`, 5 documents × 6 pages) in an isolated evaluation database (`company_support_eval`) and Chroma collection (`company_docs_eval`).

### Retrieval Comparison (30 Tuning Questions, 23 Answerable)

| Mode | Hit@1 | Hit@5 | MRR | Role Leaks |
| :--- | :---: | :---: | :---: | :---: |
| **`vector`** (`SEARCH_MODE=vector`) | `22/23` (`95.7%`) | `23/23` (`100.0%`) | `0.971` | `0/30` |
| **`hybrid`** (BM25 + Vector + RRF) | `21/23` (`91.3%`) | `23/23` (`100.0%`) | `0.946` | `0/30` |
| **`hybrid_rerank`** (`RERANK_SCORE_THRESHOLD=-8.0`) | `20/23` (`87.0%`) | `21/23` (`91.3%`) | `0.891` | `0/30` |

**Why `vector` was kept**: Neither `hybrid` nor `hybrid_rerank` beat `vector` on Hit@1 or MRR on the tuning split, so `SEARCH_MODE=vector` remained the default.

### Held-Out Final Test (30 Questions, `vector` Mode)
- **Answer Accuracy**: `29/30` (`96.7%`)
- **Citation Accuracy (answerable)**: `21/21` (`100.0%`)
- **Hit@1 / Hit@5 / MRR**: `21/21` (`100.0%`) / `21/21` (`100.0%`) / `1.000`
- **Role Leaks**: `0/30`
- **API Errors**: `0`
- **Latency**: `5.49s` avg / `8.88s` p95 (includes the `4.5s` `--delay` rate-limit sleep on 25 Gemini calls); `1.89s` avg / `5.12s` p95 excluding sleep
- **Failure (`1/30`)**: `E11` — Gemini answered `phish@northstar` instead of `phish@northstar.example` (citation `it_security_policy.pdf, page 4` was still accurate)

### Intent Routing Check (12 Synthetic Messages)
- **Routing Accuracy**: `12/12` (`100.0%`) — `question` (`3/3`), `ticket` (`3/3`), `leave` (`3/3`), `out_of_scope` (`3/3`); `0` API errors.

---

## Known Limitations

- **No OCR**: Only text-based PDFs are supported; scanned/image PDFs are rejected.
- **Duplicate Uploads Allowed**: Uploading the same PDF filename multiple times creates separate document entries.
- **In-Memory Rate Limits**: Login and chat rate-limit counters reset on backend restart and require running with a single backend worker.
- **Holidays Ignored**: Leave day counting checks Monday–Friday weekdays only and does not subtract company holidays.
- **Public Deployment Pending**: Production setup has been verified locally with `DOMAIN=localhost`; public Linux VM deployment with a real domain is not done yet.
