# Project rules
Read docs/BRD.md before any task.
If the BRD and this file differ, follow this file.

## Stack
Python 3.11, FastAPI, LangChain, MySQL 8, ChromaDB,
all-MiniLM-L6-v2 embeddings, Gemini API, React with Vite.
Do not use PostgreSQL or pgvector.
LangGraph, OCR and MCP are for later stages.

## Docker (from Stage 1)
- Use Docker Compose with frontend, backend, MySQL and ChromaDB.
- Use persistent volumes for MySQL, ChromaDB and uploaded files.
- Add health checks.
- The whole app must start with: docker compose up --build
- Keep secrets out of images and Git.

## Working rules
- Build only the stage I ask for.
- Show a plan and wait for my approval before writing code.
- Keep secrets in .env. Add .env to .gitignore.
- Provide .env.example with no real values.
- Check permissions on the server, before document search.
- Write tests and explain the code in simple words.
- Ask me if a requirement is unclear.