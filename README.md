# 💊 PharmaOrder AI

**An LLM agent + RAG system that lets pharmacies order medicines and ask drug questions over a WhatsApp-style chat, in English or Hinglish.**

[![Live demo](https://img.shields.io/badge/demo-live-brightgreen)](https://pharmacy-assistant-black.vercel.app)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![LangGraph](https://img.shields.io/badge/agent-LangGraph-purple)
![Tests](https://img.shields.io/badge/tests-250%2B-success)

Two separate apps with their own URLs, sharing one API (like in production):

| | Link | Login |
|---|---|---|
| 🏪 **Pharmacy chat app** (stands in for WhatsApp) | [pharmacy-assistant-kzpp.vercel.app](https://pharmacy-assistant-kzpp.vercel.app) | enter a demo pharmacy number (phone login, no OTP in the demo) |
| 🖥️ **Distributor dashboard** (staff only) | [pharmacy-assistant-black.vercel.app](https://pharmacy-assistant-black.vercel.app/login) | `admin@demo.com` / `Admin@12345` |

**Best demo:** open both side by side, order from the pharmacy app (*"need 20 dolo 650"* → *"haan"*), and watch the order and the agent's trace appear live in the dashboard (**💬 Conversations** and **📦 Orders**).
⏳ Free hosting: the first request can take ~50 s while the server wakes up.

> A production-style portfolio project, deployed as a live demo with synthetic data. The chat uses a simulator with the same message format as WhatsApp, not a live WhatsApp number.

---

## The problem

Indian pharma distributors take orders from hundreds of pharmacies over WhatsApp and phone. Someone reads every message ("bhai 10 dolo 650 aur 5 pan-d bhejo"), checks stock, works out tier prices and types the order in by hand. It's slow, and mistakes cost money.

## What it does

| | |
|---|---|
| 🛒 **Ordering by chat** | *"need 20 dolo 650 and 5 azee 500"* → matched to the catalogue, stock-checked, priced with the pharmacy's tier discount + GST → *"Confirm? yes/no"* → order placed |
| ✏️ **Multi-turn edits** | *"make dolo 30"*, *"remove azee"*, *"which Dolo? 1) 500 2) 650"* → *"2"* |
| 📦 **Status, stock, price** | *"where is my order"*, *"azee hai kya?"*, *"pan 40 rate?"* |
| 📚 **Medicine Q&A (RAG)** | *"azee side effects?"* → an answer **cited from FDA drug labels**, every sentence backed by a source |
| 🔁 **Info → sales** | *"acidity ke liye kya hai?"* and same-composition substitutes, with live stock and price |
| 🚑 **Safety** | Emergencies, personal-dose and diagnosis questions get a referral to a doctor or pharmacist, not an AI answer |
| 🖥️ **Live dashboard** | Orders, stock, customers and the knowledge base update in real time over WebSockets; staff watch every conversation live with the agent's step-by-step trace |

---

## Architecture

```mermaid
flowchart LR
    P["📱 Pharmacy chat app<br/>(phone login)"] -->|WhatsApp-format messages| API
    subgraph Backend["FastAPI backend"]
        API[Webhook + REST API] --> AG[LangGraph agent]
        AG --> SVC["Services<br/>pricing · stock · orders"]
        AG --> RAG["RAG<br/>BGE embeddings + BM25"]
        SVC --> BUS[Event bus]
    end
    AG <-->|understand only| LLM[(Groq LLM<br/>gpt-oss-120b)]
    SVC --> DB[(PostgreSQL / SQLite)]
    RAG --> DB
    BUS -->|WebSocket| D["🖥️ React dashboard"]
    API -->|WebSocket reply| P
```

**Deployed on free tiers:** Vercel (React) → Render (FastAPI) → Neon (PostgreSQL).

### The agent graph

```mermaid
flowchart LR
    A[load_context] --> B[understand]
    B -->|NEW_ORDER| Q[build_quote]
    B -->|CLARIFY| C[clarify]
    B -->|MODIFY| M[modify]
    B -->|CONFIRM| F[confirm]
    B -->|CANCEL / STATUS| S[cancel · status]
    B -->|STOCK / PRICE| K[stock · price]
    B -->|MEDICINE_INFO / SAFETY| I[info · RAG]
    Q & C & M & F & S & K & I --> Z[save_state]
```

1. **load_context**: who is chatting, the conversation state and any half-built cart
2. **understand**: rule-based shortcuts first (emergency words, yes/no, numbers); the LLM only for real language
3. **one branch**: deterministic code does the work (matching, stock, pricing, orders, RAG)
4. **save_state**: remembers the state so the next message continues the conversation

Every node is timed and logged. Staff see the trace live in **💬 Conversations**; pharmacies never do.

---

## 📊 Evaluation

All numbers are measured by scripts in [`backend/evals/`](backend/evals/).

### Agent: 30 labelled messages (English + Hinglish)

| Metric | Result |
|---|---|
| Intent accuracy | **100%** |
| Item extraction precision / recall / F1 | **1.0 / 1.0 / 1.0** |

### Retrieval: 27-question golden set (24 answerable + 3 off-topic)

| Method | Hit@4 | MRR |
|---|---|---|
| BM25 (keywords) | 0.79 | 0.73 |
| Hybrid (BM25 + dense, RRF) | 0.92 | **0.88** |
| **Dense (BGE embeddings), chosen** | **1.00** | 0.87 |

- **Relevance gate:** refused **3/3** off-topic questions (and wrongly blocked 1 of 24 real ones; the trade-off we chose for safety). Its threshold (0.60) was set from the score distribution: off-topic questions scored at most 0.56, real ones mostly 0.70 or more.
- **Why dense won:** questions are about meaning ("is it safe in pregnancy?"), and BM25 added noise for paraphrased queries. Hybrid ranked slightly better (MRR) but missed some top-4 results.

---

## 🧠 Key design decisions

| Decision | Why |
|---|---|
| **The LLM never touches money** | It only turns text into a validated schema. Pricing, discounts, GST and stock are deterministic, tested code. |
| **Shortcuts before the LLM** | "yes", "haan", "2" and emergency words skip the model, which is faster, free and can't be misread. |
| **Structured output (Pydantic)** | Code can check and act on the LLM's answer; free text can't safely trigger an order. |
| **Oversell-proof stock** | A conditional SQL update inside a savepoint, with stock re-checked at confirm time. Two chats can't sell the same last strip. |
| **Section-aware chunking** | Questions map to label sections (side effects → Adverse Reactions), so filtering by ingredient + section removes most wrong matches. |
| **Citations or nothing** | Every sentence must cite `[n]`. A failed check gets one retry, then falls back to quoting the top source. |
| **Events after commit** | Dashboard events are published only after the database commit, so the UI never shows an order that rolled back. |
| **Two separate apps** | Pharmacies log in by phone and see only their own chat, with no agent internals. Staff log in by email. Tokens carry a type, so a pharmacy token is rejected by every admin endpoint (tested). |
| **Channel adapter** | The webhook uses WhatsApp's payload format, so going live is one new adapter; the agent and services don't change. |
| **Provider-agnostic LLM** | When Groq retired the original model, switching was a config change. |

---

## 🛠 Tech stack

| Layer | Tools |
|---|---|
| **AI** | LangGraph, LangChain, Groq (`openai/gpt-oss-120b`), fastembed (`BAAI/bge-small-en-v1.5`), rank-bm25, NumPy |
| **Backend** | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic, PyJWT, WebSockets |
| **Data** | PostgreSQL (Neon) in production, SQLite locally, openFDA drug labels |
| **Frontend** | React 19, Vite, Tailwind CSS 4, React Query, Recharts |
| **Deploy** | Vercel, Render, Neon |

---

## 📁 Project structure

```
backend/
  app/
    agent/      LangGraph graph, LLM understanding, prompts, reply templates
    kb/         RAG: ingest (fetch, chunk, embed), search (dense/BM25/RRF), cited answers + safety
    services/   orders, inventory, pricing, catalogue matching, pharmacies
    api/        REST + WebSocket endpoints (admin, chat webhook, auth, knowledge base)
    channels/   WhatsApp-format simulator adapter
    db/         SQLAlchemy models
  alembic/      database migrations
  evals/        agent + RAG evaluation scripts and results
  scripts/      seed demo data, build the knowledge base, copy it to production
  tests/        250+ pytest tests
pharmacy-chat/  React app for pharmacies: phone login + chat (uses /api/pharmacy/*, /ws/pharmacy)
admin-dashboard/ React staff dashboard: Orders, Conversations, Stock, Customers, Knowledge Base, Settings (uses /api/admin/*)
knowledge_base/ manual notes for India-only drugs
docs/DEPLOY.md  free-tier deployment guide
```

---

## 🚀 Run locally

Requires Python 3.12, Node 20+ and [uv](https://docs.astral.sh/uv/). Get a free LLM key at [console.groq.com](https://console.groq.com).

```bash
# 1. Python environment (once)
uv venv ~/.venvs/pharma-order-ai --python 3.12 --no-project
#    Windows (PowerShell):  ~\.venvs\pharma-order-ai\Scripts\Activate.ps1
#    macOS/Linux:           source ~/.venvs/pharma-order-ai/bin/activate

# 2. Backend
cd backend
uv pip install -r requirements.txt
cp .env.example .env               # add your GROQ_API_KEY
alembic upgrade head               # create tables
python -m scripts.seed             # demo data (40 pharmacies, catalogue, 12 months of orders)
python -m scripts.ingest_kb        # knowledge base from openFDA (first run ~15 min, then cached)
uvicorn app.main:app --reload      # http://localhost:8000/docs

# 3. Pharmacy chat app (second terminal)
cd pharmacy-chat
npm install
npm run dev                        # http://localhost:5174

# 4. Staff dashboard (third terminal)
cd admin-dashboard
npm install
npm run dev                        # http://localhost:5173
```

Pharmacy app: http://localhost:5174 (pick a demo pharmacy). Dashboard: log in with `admin@demo.com` / `Admin@12345` (or `staff@demo.com` / `Staff@12345`).

### Tests and evals

```bash
cd backend
pytest                             # 250+ tests, no LLM calls (the LLM is faked)
python -m evals.run_rag            # retrieval ablation (free, no LLM)
python -m evals.run                # agent eval on 30 messages (uses your Groq key)
python -m scripts.chat_cli --trace # chat with the agent in the terminal
```

Deployment steps are in [docs/DEPLOY.md](docs/DEPLOY.md).

---

## ⚠️ Limitations and next steps

- **Data:** pharmacies and orders are synthetic. Drug information comes from **US FDA labels**, so Indian pack inserts may differ; answers name their source.
- **Coverage:** 45 of 56 catalogue ingredients have a source (missing: mostly vitamins and India-only drugs).
- **Eval size:** 30 agent cases and 27 RAG questions. Good for catching regressions, too small for strong statistical claims.
- **Free hosting:** the backend sleeps when idle; one process means in-memory rate limits and no horizontal scaling.
- **Next:** cross-encoder reranker, LLM-as-judge faithfulness scoring, demand forecasting, voice-note orders, real WhatsApp adapter.
