# Travel Concierge: security resources (secrets + Model Armor).

# --- Secret Manager -----------------------------------------------------------
# The secret *container* is managed here; the value is added out-of-band so it
# never appears in Terraform state, tfvars or the repository:
#   printf '%s' "$CLIENT_SECRET" | gcloud secrets versions add \
#     calendar-oauth-client-secret --data-file=- --project=$PROJECT_ID
resource "google_secret_manager_secret" "calendar_oauth_client_secret" {
  project   = var.project_id
  secret_id = "calendar-oauth-client-secret"

  replication {
    auto {}
  }

  labels = {
    app = "travel-concierge"
  }

  depends_on = [google_project_service.services]
}

# Only the agent's own identity may read the secret.
resource "google_secret_manager_secret_iam_member" "agent_reads_calendar_secret" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.calendar_oauth_client_secret.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "principal://${google_vertex_ai_reasoning_engine.app.spec[0].effective_identity}"
}

# --- Model Armor ----------------------------------------------------------------
# Screens user prompts and model responses (used by app/plugins/guardrails.py).
resource "google_model_armor_template" "travel" {
  project     = var.project_id
  location    = var.region
  template_id = "travel-concierge-guardrails"

  filter_config {
    rai_settings {
      rai_filters {
        filter_type      = "DANGEROUS"
        confidence_level = "MEDIUM_AND_ABOVE"
      }
      rai_filters {
        filter_type      = "HARASSMENT"
        confidence_level = "MEDIUM_AND_ABOVE"
      }
      rai_filters {
        filter_type      = "HATE_SPEECH"
        confidence_level = "MEDIUM_AND_ABOVE"
      }
      rai_filters {
        filter_type      = "SEXUALLY_EXPLICIT"
        confidence_level = "MEDIUM_AND_ABOVE"
      }
    }
    pi_and_jailbreak_filter_settings {
      filter_enforcement = "ENABLED"
      confidence_level   = "MEDIUM_AND_ABOVE"
    }
    malicious_uri_filter_settings {
      filter_enforcement = "ENABLED"
    }
    sdp_settings {
      basic_config {
        filter_enforcement = "ENABLED"
      }
    }
  }

  depends_on = [google_project_service.services]
}

output "model_armor_template" {
  description = "Set as MODEL_ARMOR_TEMPLATE for local runs and deploys."
  value       = google_model_armor_template.travel.id
}

output "calendar_secret_resource" {
  description = "Set CALENDAR_OAUTH_CLIENT_SECRET_SECRET=<this>/versions/latest for local runs."
  value       = google_secret_manager_secret.calendar_oauth_client_secret.id
}
