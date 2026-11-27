# Business Travel Planner (agentic)

A corporate trip planner. An employee enters a trip (route, dates, budget, fixed meetings, cost centre). A team of
agents researches the destinations, compares flights and hotels, fits the budget and company policy, and builds a
day-by-day itinerary around the meetings. The employee then changes the plan in plain English
("reduce the budget by 10%", "add Paris", "make it 3 travellers") and only the affected agents re-run.

**Nothing is ever booked or paid by this system.** Booking needs an explicit approval, and approval only records a
hand-off to the company travel desk.

Stack: React (Vite) · FastAPI · LangGraph · PostgreSQL · FAISS · optional LLM (Anthropic API).

## Quick start

### Option A: Docker (PostgreSQL + backend + UI)

```bash
cp .env.example .env        # set JWT_SECRET to a long random string
docker compose up --build
```

Open http://localhost:8080, register, and plan a trip.

### Option B: run locally (SQLite, no Docker)

```bash
# backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export JWT_SECRET="a-long-random-string-of-at-least-32-characters"
uvicorn app.main:app --reload            # http://localhost:8000/docs

# frontend (second terminal)
cd frontend
npm install
npm run dev                              # http://localhost:5173 (proxies /api to :8000)
```

With no `DATABASE_URL` the backend uses a local SQLite file. For PostgreSQL set
`DATABASE_URL=postgresql://user:password@host:5432/dbname`. Tables are created on start-up.

All keys come from environment variables (see `.env.example`). No credential is in the code.

## Try it

Sample data covers **London, Paris, Singapore, New York, Mumbai, Berlin**. Plan for example
Mumbai → London, 4 nights, USD 3,000, then type into the chat:

| You type | What happens | Agents re-run |
|---|---|---|
| Reduce the budget by 10% | New budget, re-selects flights/hotels if needed | budget → itinerary → validation |
| Replace the Tower of London with Borough Market | Only that day changes; the wish is remembered | itinerary → validation |
| Make it 3 travellers | Prices recomputed per traveller | comparison → budget → itinerary → validation |
| Add Paris | New destination, nights are shared | all agents |
| Change the dates to 2027-03-02 to 2027-03-06 | Weather and prices re-checked | all agents |
| Why did you choose this hotel? | Answers from the plan and policy. No re-run | none |
| Book this trip | Creates an approval request. Books nothing | none |
| Add Atlantis | Explains it is unknown. Plan unchanged | none |

## How it works

```
React UI ──► FastAPI ──► LangGraph workflow ──► agents ──► tool registry ──► adapters (live or sample)
                │                │                              │
                └── PostgreSQL ◄─┴── traces, versions, changes ◄─┘          FAISS knowledge base (policy + guides)
```

**Agents** (`backend/app/agents/`)

1. **Travel Research**: weather, places, destination guides, company policy excerpts.
2. **Flight & Hotel Comparison**: ranks options (cheapest, fastest, best value) and checks each against policy.
3. **Budget Optimisation**: picks the best affordable combination. If over budget, offers concrete alternatives with savings.
4. **Itinerary Planning**: fits meetings, opening hours, travel time and pace into each day.
5. **Validation**: 12 checks (dates, overlaps, hours, budget, policy, sample-data warning and more).
6. **Conversational Assistant**: understands requests, updates the stored trip, answers questions.

The LangGraph graph (`workflow/graph.py`) is the orchestrator. It starts at whichever agent a change affects, and
re-runs the itinerary if paid activities exceed the budget cap.

**Harness** (`backend/app/harness/`): every agent declares the tools it may use (`permissions.py`), validates its
input and structured JSON output, retries on failure, and has a timeout. A failed live tool falls back to sample
data **and says so**. Every run is stored as an `AgentRun` with its tool calls, retries and errors, and is shown in
the "Agent log & quality" tab.

**Company policy** is one file, `backend/app/policy.py` (hotel caps, business class only on flights of 6 hours or more,
meal and transport allowances, 7 days advance booking, manager sign-off above USD 3,000). The matching text for the
knowledge base is `knowledge/company_travel_policy.md`; a test checks the two agree. Edit both together.

### Live data versus sample data

Every price, time and place carries a source label, shown in the UI:

| Label | Meaning |
|---|---|
| LIVE | Returned by a provider API (Open-Meteo, Amadeus, OpenTripMap, OpenRouteService) |
| SAMPLE DATA | Development adapter. **Not real availability.** A banner is shown and approvals need an acknowledgement |
| ESTIMATE | Calculated here (distances, allowances) |
| KNOWLEDGE BASE | Retrieved from curated documents (RAG). Never presented as live |

Without API keys the system runs entirely on sample data. Weather uses Open-Meteo, which needs no key.

### Approvals

`POST /api/trips/{id}/approvals` creates a request. `POST /api/approvals/{id}/decision` approves or rejects it.
Approving a plan with sample prices requires `acknowledge_sample_data: true`. A request becomes invalid if the plan
changes afterwards. The only code that can run `execute_booking` is the approvals endpoint, and it records a
hand-off (`booking_reference: null`, `payment_taken: false`).

### Database

PostgreSQL tables: `users`, `user_preferences`, `trips`, `itinerary_versions`, `messages`, `agent_runs`,
`trip_changes`, `approvals`. Each change creates a new itinerary version; old versions stay readable.

## Checks

```bash
./scripts/check.sh                       # backend tests, benchmark, frontend tests, frontend build
cd backend && python -m app.evaluation   # evaluation benchmark only (JSON)
TEST_DATABASE_URL="postgresql://user:pw@host:5432/db" pytest   # adds the PostgreSQL tests
```

Backend tests cover input validation, tools and API failures, the harness (permissions, retry, timeout), RAG,
each agent, the workflow, replanning, conversation memory, the HTTP API end to end, approvals, and evaluation
metrics. Metrics reported per trip: task completion, tool-call success, response validity, planning accuracy,
retries and fallbacks.

## Known limitations

* **Live adapters are not verified against real credentials.** They are tested only with stubbed HTTP responses.
  Try them with your own keys in a test environment before relying on them.
* Sample data covers six cities only, with eight places each.
* The default retrieval embedder is lexical (word-based), not semantic. Set `EMBEDDING_BACKEND` to use
  sentence-transformers if installed.
* Amadeus hotel results give no star rating or guest score (shown as unknown).
* Guides and policy text are curated starter content. Have your travel team review them.
* Without `ANTHROPIC_API_KEY` the assistant uses rule-based parsing, so unusual phrasing may not be understood.
  The LLM only parses requests and writes text. It never produces prices or totals.
* Booking only records a hand-off to the travel desk. Integrating a real booking system is out of scope.
* Currency is USD throughout.
