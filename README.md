# ✈️ Travel Concierge: a production-style multi-agent ADK agent

A travel concierge built with Google's **[Agent Development Kit (ADK)](https://adk.dev/)**.
It runs **locally** in the ADK Web UI and in production on **Agent Runtime (Vertex
AI Agent Engine)**, published to **Gemini Enterprise**.

It plans a trip end to end: destination ideas (with Google Search grounding),
flights and hotels (a deterministic mock catalogue), a day-by-day itinerary that
it checks against your constraints before showing it, mock bookings that only go
through after you approve them, and adding the trip to your **Google Calendar**
(OAuth).

The project is built to show *how* to build an agent well: every item on the
AgentOps review matrix is implemented and documented. See
[docs/rubric-mapping.md](docs/rubric-mapping.md).

> Started from the official ready-made template: `agents-cli scaffold create
> travel-concierge --agent adk_python --deployment-target agent_runtime --cicd-runner github_actions`
> ([Agents CLI](https://github.com/google/agents-cli)).

---

## Architecture

```mermaid
flowchart TD
  U([Traveler<br/>ADK Web UI · Gemini Enterprise]) --> G{{GuardrailsPlugin<br/>injection · PII · Model Armor · budget policy}}
  G --> C[travel_concierge<br/>Coordinator · Flash]
  C -->|transfer| OS[trip_options_scout<br/>Sequential]
  OS --> PS[Parallel: flight_scout ∥ hotel_scout] --> SY[options_synthesizer]
  C -->|transfer| FS[flight_specialist<br/>search · HITL hold]
  C -->|transfer| HS[hotel_specialist<br/>search · HITL booking]
  C -->|transfer| IP[itinerary_planner<br/>Sequential]
  IP --> D[drafter · Pro] --> L[[Loop ≤2: critic · Pro → quality gate → refiner · Pro]] --> P[presenter · Flash]
  C -->|AgentTool| R[destination_researcher<br/>Google Search]
  C -->|OAuth + HITL| CAL[(Google Calendar)]
  C <-->|preload / background write| MB[(Memory Bank<br/>PII-redacted)]
  C <--> S[(Sessions<br/>Agent Runtime / SQLite)]
  O{{ObservabilityPlugin<br/>JSON intent/outcome logs · OTel → Cloud Trace}} -.-> C
```

| Concern | Implementation |
|---|---|
| Orchestration | Coordinator plus **Sequential**, **Parallel** and **Loop** patterns, and an **AgentTool** ([app/agent.py](app/agent.py), [app/sub_agents/](app/sub_agents)) |
| Model routing | Flash for routing, search and summaries; Pro for planning and critique ([app/models.py](app/models.py)) |
| Tools | Pydantic-constrained `SchemaTool`s that return a structured error with a `recovery_hint` instead of failing ([app/tools/](app/tools), [app/schemas.py](app/schemas.py)) |
| Safety | Guardrails plugin (prompt injection, PII, **Model Armor**, budget policy), itinerary self-evaluation loop, **human approval** before every booking or calendar write |
| Memory | Sessions (Agent Runtime, or SQLite locally), user-scoped preferences, **Memory Bank** written in the background after PII redaction, event **compaction**, **context caching** |
| Observability | Structured JSON logs (`google-cloud-logging`), intent/outcome events, **OpenTelemetry → Cloud Trace**, **Cloud DLP** PII redaction |
| AgentOps | Golden evaluation set with pass thresholds, offline unit tests with a scripted LLM, GitHub Actions, **Terraform**, **Secret Manager**, gitleaks |

## Quick start (local)

Prerequisites: Python 3.11+, [`uv`](https://docs.astral.sh/uv/), the
[`gcloud` CLI](https://cloud.google.com/sdk), and a Google Cloud project with
Vertex AI enabled.

```bash
uv tool install google-agents-cli          # Agents CLI (scaffold, run, eval, deploy, publish)
git clone https://github.com/franksouliere-sketch/travel-concierge.git
cd travel-concierge
cp .env.example .env                       # set GOOGLE_CLOUD_PROJECT (no secrets go here)
gcloud auth application-default login
agents-cli install                         # uv sync
make playground                            # ADK Web UI → http://localhost:8501 (persistent sessions + memory)
```

Try these prompts:

1. *"Plan a 4-day trip from SFO to Lisbon on 2027-05-10, 2 travelers, $5,000, we love food. I'm vegetarian."*
2. *"Show me complete packages."* Flights and hotels are searched in parallel.
3. *"Hold the best-value flight."* Check the **confirmation prompt** before anything is booked.
4. *"Make a day-by-day itinerary."* The draft is critiqued and refined before you see it.
5. Start a **new session**: *"Plan something for October."* It remembers you're vegetarian.

Quick checks without the UI:

```bash
agents-cli run "Which destinations do you support?"
uv run pytest tests/unit          # 68 offline tests, no credentials needed
agents-cli eval run               # golden evaluation set (needs Gemini access)
```

## Deploy to Agent Runtime and publish to Gemini Enterprise

The full walkthrough is in [docs/deployment.md](docs/deployment.md). In short:

```bash
# 1. Infrastructure (APIs, Secret Manager, Model Armor, IAM, bucket)
cd deployment/terraform/single-project && terraform init && terraform apply -var project_id=$PROJECT_ID

# 2. Store the OAuth client secret in Secret Manager (it never touches the repo)
printf '%s' "$CLIENT_SECRET" | gcloud secrets versions add calendar-oauth-client-secret --data-file=-

# 3. Deploy
agents-cli deploy --project $PROJECT_ID --region us-central1 \
  --secrets "CALENDAR_OAUTH_CLIENT_SECRET=calendar-oauth-client-secret:latest" \
  --update-env-vars "PII_REDACTION_MODE=dlp,MODEL_ARMOR_TEMPLATE=$TEMPLATE,CALENDAR_OAUTH_CLIENT_ID=$CLIENT_ID" \
  --min-instances 0 --cpu 1 --memory 2Gi

# 4. Register the Calendar OAuth authorization, then publish
uv run python scripts/register_calendar_authorization.py
agents-cli publish gemini --registration-type adk \
  --gemini-app-id projects/$PN/locations/global/collections/default_collection/engines/$APP_ID \
  --display-name "Travel Concierge" \
  --authorization-id projects/$PN/locations/global/authorizations/travel-calendar-auth
```

## Repository layout

```text
app/
  agent.py                 coordinator + App (plugins, compaction, caching)
  sub_agents/              options (parallel), booking specialists, itinerary (loop), research
  tools/                   schema-constrained tools, guided errors, HITL wrappers, Calendar OAuth
  plugins/                 guardrails.py, observability.py (runner-wide)
  observability/           JSON logging, OTel helpers, PII redaction (DLP / regex)
  memory.py                background, PII-redacted Memory Bank writes
  prompts/constitution.md  shared persona, domain knowledge and hard rules
  schemas.py  models.py  config.py  data/mock_travel.py
deployment/terraform/      single-project + CI/CD stacks (incl. security.tf)
tests/unit/                offline tests (scripted LLM runner tests, guardrails, PII, schemas)
tests/eval/                golden dataset + LLM judge + trajectory metric with thresholds
.github/workflows/         PR checks, staging deploy, production deploy
docs/                      architecture, rubric mapping, deployment, demo script
```

## Notes

* Flights, hotels and bookings are **mock data** (deterministic, free, reproducible).
  No payment is ever taken.
* `SequentialAgent`, `ParallelAgent` and `LoopAgent` are flagged as deprecated in
  ADK 2.x in favour of `Workflow`, but `Workflow` can't yet be a sub-agent of an
  `LlmAgent` coordinator, so this project keeps the classic agents. See
  [docs/architecture.md](docs/architecture.md).

## License

Apache 2.0. See [LICENSE](LICENSE). Portions are generated from Google's Agents CLI
template (Apache 2.0).
