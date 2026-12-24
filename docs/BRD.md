BRD: Enterprise Support AI Agent
1. Purpose

Employees lose time searching company documents and waiting for repeated answers. This system answers from approved documents, raises tickets and asks a human before risky actions. It is a portfolio project using made-up data.

2. Goals (targets to test)
At least 85% correct answers on a 50-question test set
Every document answer shows its source
No restricted content shown to the wrong role
Typical response time under 8 seconds

3. Users
Role	Can do
Employee	Ask questions, raise and track tickets, request leave
Approver	Approve or reject requests
Admin	Upload documents, set access, view logs

4. Scope
In: login and roles, document upload, OCR, answers with sources, tickets, leave, approvals, feedback, logs.
Out: payroll, voice calls, mobile app, model training, real company data.

5. Functional requirements
ID	Requirement	Priority
FR1	Users log in and get a role	Must
FR2	Admin uploads PDFs and scans and sets access	Must
FR3	System extracts, splits and indexes text	Must
FR4	Answers show document name and page	Must
FR5	Says "I don't know" when no source is found	Must
FR6	Agent creates and tracks tickets through MCP tools	Must
FR7	Leave requests wait for approval	Must
FR8	Users rate answers	Should
FR9	Admin sees errors, cost and response time	Should

6. Non-functional requirements
Hashed passwords, secrets in .env, permission checks on the server
Text inside documents is information, never instructions
Retry limits, agent step limit, clear error messages
Tests, Docker setup and README

7. Business logic
Identify the user and role.
Classify the request: question, ticket, leave or out of scope.
Question: search only permitted documents. Answer with the source, or say "I don't know" and offer a ticket.
Ticket: collect details, check for a similar open ticket, create after the user confirms.
Leave: check dates and balance, send to approver, change balance only after approval.
Out of scope: decline politely.
Log the action and result.
Business rules
BR1: No source means no policy answer.
BR2: Check permissions before search.
BR3: Nobody approves their own request.
BR4: Leave cannot exceed balance or overlap approved leave.
BR5: A repeated request must not create a second ticket.

8. Architecture
React (Vite) web app
FastAPI backend
LangGraph agent
Retrieval service using ChromaDB, with role filtering
MySQL 8 for users, document details, tickets, leave and logs
all-MiniLM-L6-v2 embeddings and Gemini API
MCP tool server
Document pipeline with PaddleOCR

Question flow: React → FastAPI (login check) → agent → ChromaDB → Gemini → answer with source. Upload flow: upload → text extraction or OCR → chunking → embeddings → ChromaDB; document details → MySQL.

9. Delivery stages
Login and roles, text PDF upload, basic RAG (no agent yet)
Better search and evaluation
LangGraph agent, tickets, leave, MCP and approval
OCR and guardrails
Feedback, logging, Docker and deployment
10. Risks
Risk	Handling
Wrong answer	Sources, refusal rule, test set
Poor OCR	Review text before indexing
Hidden instructions in documents	Limit tool permissions, require approval
High API cost	Usage limits and caching
Too much scope	Finish Must items first