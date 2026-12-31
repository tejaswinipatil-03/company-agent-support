Do not add features. Write README.md with setup, .env settings,
run and test steps, architecture diagram and known limitations.
Check for hardcoded secrets. Then commit nothing; just report.

---

## Stage 2 Evaluation Results

All evaluation tests use **made-up fictional company documents** (`eval/docs/`: 5 PDFs, 6 pages each) and an isolated MySQL database (`company_support_eval`) + ChromaDB collection (`company_docs_eval`).

### Retrieval Mode Comparison (30 Tuning Questions)
- **`vector`** (`SEARCH_MODE=vector`): Hit@1 `22/23` (`95.7%`), Hit@5 `23/23` (`100.0%`), MRR `0.971`, Role Leaks `0/30`
- **`hybrid`** (BM25 + Vector + RRF): Hit@1 `21/23` (`91.3%`), Hit@5 `23/23` (`100.0%`), MRR `0.946`, Role Leaks `0/30`
- **`hybrid_rerank`** (Hybrid + Cross-Encoder `ms-marco-MiniLM-L-6-v2`): Best at `RERANK_SCORE_THRESHOLD=-8.0` gave Hit@1 `20/23` (`87.0%`), Hit@5 `21/23` (`91.3%`), MRR `0.891`, Role Leaks `0/30`

Because neither `hybrid` nor `hybrid_rerank` beat `vector`, **`SEARCH_MODE=vector`** was kept as the default.

### Held-Out Final Test (30 Questions, `vector` Mode)
- **Answer Accuracy**: `29/30` (`96.7%`)
- **Citation Accuracy (answerable)**: `21/21` (`100.0%`)
- **Hit@1 / Hit@5 / MRR**: `21/21` (`100.0%`) / `21/21` (`100.0%`) / `1.000`
- **Role Leaks**: `0/30`
- **API Errors**: `0`
- **Latency**: `5.49s` avg / `8.88s` p95 (includes the `4.5s` `--delay` sleep on 25 Gemini calls; excluding the rate-limit sleep: **`1.89s` avg / `5.12s` p95**)
- **Failure (`1/30`)**: `E11` — Gemini answered `phish@northstar` instead of `phish@northstar.example` (citation `it_security_policy.pdf, page 4` was still accurate).

### Rate Limiting Note
Login (per IP and per email) and chat (per user) rate limits are stored in memory in the backend process: counters reset when the backend restarts and require running with a **single backend worker**.