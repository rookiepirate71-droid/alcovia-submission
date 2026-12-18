# Alcovia Tool Layer

### A safer bridge between an AI assistant and the people it supports.

Alcovia is a mentorship program for teens and their families. This project is a small HTTP service that gives an AI assistant a carefully scoped set of tools for answering program questions and handling routine requests.

The assistant can ask. The service checks who is asking, what they are allowed to see, and whether an action follows policy before returning or changing anything.

---

## What it can do

**Find information** — list students in scope, read roadmaps, view sessions and progress, and search program FAQs.

**Handle requests** — reschedule an eligible session, contact a coach, or record feedback. Actions are validated and logged.

**Keep boundaries** — responses use explicit allow-lists, internal notes stay private, and out-of-scope records do not reveal whether they exist.

## How it works

```text
Person → AI assistant → Alcovia Tool Layer → scoped data and policy checks
                              ↓
                    safe answer or refusal
```

The model never receives direct database access. The service owns identity checks, privacy scope, scheduling rules, and action handling.

## Run locally

Requires Python 3.11 or newer.

```bash
cd alcovia-submission
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

The service listens at `http://127.0.0.1:8000`.

## API at a glance

| Route | Purpose |
| --- | --- |
| `GET /tools` | List available tools and their JSON Schemas |
| `POST /tools/{tool_name}` | Call a read or action tool |
| `POST /reset` | Restore fixture data and clear the action log |
| `GET /healthz` | Check service health |

Tool calls return a consistent JSON envelope for both success and refusal. Read tools cover student lists, roadmaps, sessions, progress, and FAQs. Action tools cover rescheduling, coach escalation, and feedback.

## Design notes

- Scope is derived from the caller's role and verified identity.
- Only documented fields are projected into responses.
- Actions run under a shared lock and are logged only after validation succeeds.
- FAQ search is deterministic and does not call an AI model.
- The service uses the fixed reference time in `data/meta.json`, so temporal behavior is reproducible.

## Tests

```bash
python -m pytest -q
```

The test suite covers the API contract, privacy boundaries, time handling, FAQ behavior, action rules, and adversarial inputs.

## Project layout

```text
app/       HTTP routes, identity checks, schemas, and tool handlers
data/      deterministic sample fixtures
tests/     API, policy, privacy, and behavior tests
```

> **Sample data:** The included records are fixtures for local development and testing. Do not use them as real participant data.
