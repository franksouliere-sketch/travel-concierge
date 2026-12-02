# Deploying Travel Concierge (Agent Runtime + Gemini Enterprise)

Everything below runs from a machine with `gcloud` and `uv` installed and
authenticated (`gcloud auth login` and `gcloud auth application-default login`).

```bash
export PROJECT_ID=your-project-id
export REGION=us-central1
export PN=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
gcloud config set project $PROJECT_ID
```

## 1. Provision infrastructure (Terraform)

```bash
cd deployment/terraform/single-project
terraform init
terraform apply -var project_id=$PROJECT_ID -var region=$REGION \
  -var calendar_oauth_client_id=$CLIENT_ID
export TEMPLATE=$(terraform output -raw model_armor_template)
cd -
```

This enables the APIs (Vertex AI, Secret Manager, DLP, Model Armor, Calendar,
Discovery Engine, Logging and Trace) and creates the Agent Runtime resource, the
logs bucket and telemetry sinks, the **Secret Manager** secret container (no
value), the **Model Armor** template, and the IAM roles for the agent identity.

## 2. OAuth client and secret

1. In the Cloud Console go to **APIs & Services → Credentials → Create OAuth
   client ID → Web application**, and add these redirect URIs:
   * `http://localhost:8501/dev-ui/` (local ADK Web UI: `make playground`)
   * `https://vertexaisearch.cloud.google.com/oauth-redirect` (Gemini Enterprise)
2. Add the scope `https://www.googleapis.com/auth/calendar.events` to the
   consent screen.
3. Store the client secret in Secret Manager. It never goes in `.env`, the repo
   or Terraform state:
   ```bash
   read -rs CLIENT_SECRET && printf '%s' "$CLIENT_SECRET" | \
     gcloud secrets versions add calendar-oauth-client-secret --data-file=-
   unset CLIENT_SECRET
   ```

## 3. Evaluate, then deploy

```bash
agents-cli eval run          # must end with RESULT: PASS
agents-cli deploy --project $PROJECT_ID --region $REGION \
  --secrets "CALENDAR_OAUTH_CLIENT_SECRET=calendar-oauth-client-secret:latest" \
  --update-env-vars "PII_REDACTION_MODE=dlp,MODEL_ARMOR_TEMPLATE=$TEMPLATE,CALENDAR_OAUTH_CLIENT_ID=$CLIENT_ID" \
  --min-instances 0 --cpu 1 --memory 2Gi
```

`deployment_metadata.json` records the Agent Runtime resource name.

## 4. Register the OAuth authorization and publish to Gemini Enterprise

```bash
GEMINI_LOCATION=global uv run python scripts/register_calendar_authorization.py
agents-cli publish gemini --registration-type adk \
  --gemini-app-id "projects/$PN/locations/global/collections/default_collection/engines/$GEMINI_APP_ID" \
  --display-name "Travel Concierge" \
  --description "Plans trips: ideas, flights, hotels and day-by-day itineraries" \
  --tool-description "Plan trips, compare packages, book (mock) and add to Google Calendar" \
  --authorization-id "projects/$PN/locations/global/authorizations/travel-calendar-auth"
```

## 5. Verify

* **Gemini Enterprise:** open the app → Agents → *Travel Concierge*, run the
  prompts from [DEMO.md](../DEMO.md), and approve a booking.
* **Cloud Trace:** find one trace spanning invocation → coordinator → parallel
  scouts → tools → LLM calls, plus `guardrails.screen_input` and
  `model_armor.*` spans.
* **Cloud Logging:** `jsonPayload.event="tool_intent"` and `"tool_outcome"`
  pairs, with matching `function_call_id` and redacted arguments.
* **Memory Bank:** in a **new** session the agent recalls the traveler's
  preferences.

### Verify persistence (local)

With `SESSION_SERVICE_URI=sqlite:///./.adk/sessions.db` and
`MEMORY_SERVICE_URI=sqlite:///./.adk/memory.db`, stop and restart
`make playground`. Previous sessions are still listed, and a new
session already has `user:preferences`.

## 6. CI/CD (GitHub Actions)

* `pr_checks.yaml` runs on every PR and push: gitleaks, ruff, codespell, offline
  unit tests, and `terraform fmt`/`validate`. When GCP is connected, it also
  runs integration tests and the golden-set eval (`agents-cli eval run` with
  thresholds).
* `staging.yaml` / `deploy-to-prod.yaml` deploy with `agents-cli deploy`
  (secrets come from Secret Manager; production needs an approval).
* To connect GitHub to GCP **without keys**, apply
  `deployment/terraform/cicd` (Workload Identity Federation). It creates the
  repository secrets `WIF_POOL_ID`, `WIF_PROVIDER_ID` and `GCP_SERVICE_ACCOUNT`
  and the variables. Also set the repo variables `MODEL_ARMOR_TEMPLATE` and
  `CALENDAR_OAUTH_CLIENT_ID`.
