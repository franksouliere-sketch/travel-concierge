# Travel Concierge: convenience targets (wrap agents-cli / adk / uv).
# Usage: make <target>   (see README.md)

PORT ?= 8501
REGION ?= us-central1

.PHONY: install playground test lint eval deploy register-oauth publish

install:            ## Install dependencies (uv sync)
	agents-cli install

playground:         ## ADK Web UI with persistent local sessions + memory, traces to Cloud Trace
	mkdir -p .adk
	uv run adk web . --port $(PORT) --allow_origins "*" --reload_agents --otel_to_cloud \
	  --session_service_uri sqlite:///./.adk/sessions.db \
	  --memory_service_uri sqlite:///./.adk/memory.db

test:               ## Offline unit tests (no credentials needed)
	uv run pytest tests/unit -q

lint:               ## ruff + codespell
	uv run ruff check app tests && uv run ruff format --check app tests && uv run codespell app tests docs README.md

eval:               ## Golden-set evaluation with thresholds (needs Gemini access)
	agents-cli eval run

deploy:             ## Deploy to Agent Runtime (requires PROJECT_ID, TEMPLATE, CLIENT_ID)
	agents-cli deploy --project $(PROJECT_ID) --region $(REGION) \
	  --secrets "CALENDAR_OAUTH_CLIENT_SECRET=calendar-oauth-client-secret:latest" \
	  --update-env-vars "PII_REDACTION_MODE=dlp,MODEL_ARMOR_TEMPLATE=$(TEMPLATE),CALENDAR_OAUTH_CLIENT_ID=$(CLIENT_ID)" \
	  --min-instances 0 --cpu 1 --memory 2Gi

register-oauth:     ## Register the Calendar OAuth authorization with Gemini Enterprise
	uv run python scripts/register_calendar_authorization.py

publish:            ## Publish to Gemini Enterprise (requires PN, GEMINI_APP_ID)
	agents-cli publish gemini --registration-type adk \
	  --gemini-app-id "projects/$(PN)/locations/global/collections/default_collection/engines/$(GEMINI_APP_ID)" \
	  --display-name "Travel Concierge" \
	  --description "Plans trips: ideas, flights, hotels and day-by-day itineraries" \
	  --tool-description "Plan trips, compare packages, book (mock) and add to Google Calendar" \
	  --authorization-id "projects/$(PN)/locations/global/authorizations/travel-calendar-auth"
