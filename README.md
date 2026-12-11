# 💊 PharmaOrder AI

A conversational ordering and medicine-information platform for pharma distributors.

Pharmacies chat with an AI assistant to place orders and ask about medicines (uses, side effects, interactions, storage, substitutes), with answers cited from official drug labels. The distributor runs everything from a live admin dashboard.

> 🚧 Work in progress. Full README with demo, architecture and evaluation results coming soon.

## Planned stack
FastAPI · SQLAlchemy · LangGraph · Groq LLM · RAG (openFDA labels, Chroma, BM25) · React · Tailwind · WebSockets · PostgreSQL · Docker

## Run the backend locally

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
# 1. Create the environment (once). Kept outside OneDrive/project folder on purpose.
uv venv ~/.venvs/pharma-order-ai --python 3.12 --no-project

# 2. Activate it
#    Windows (PowerShell):  ~\.venvs\pharma-order-ai\Scripts\Activate.ps1
#    Windows (Git Bash):    source ~/.venvs/pharma-order-ai/Scripts/activate
#    macOS/Linux:           source ~/.venvs/pharma-order-ai/bin/activate

# 3. Install packages
cd backend
uv pip install -r requirements.txt

# 4. Config: copy the example and fill in your keys
cp .env.example .env

# 5. Create tables and demo data
alembic upgrade head
python -m scripts.seed            # add --reset to wipe and re-seed

# 6. Run
uvicorn app.main:app --reload      # http://localhost:8000/docs
pytest                             # run tests
```

Frontend (second terminal):

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173  (login: admin@demo.com / Admin@12345)
```
