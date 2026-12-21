# ─── Cloud Run Service: web app + agent ──────────────────────────────────────
resource "google_cloud_run_v2_service" "web" {
  name                = var.service_name
  location            = var.region
  project             = var.app_project_id
  deletion_protection = false

  template {
    service_account = google_service_account.web.email
    timeout         = "300s"

    scaling {
      min_instance_count = 0 # scale to zero = no idle cost
      max_instance_count = 2 # hard ceiling on spend
    }

    max_instance_request_concurrency = 40

    containers {
      image = local.image

      ports {
        container_port = 8080
      }

      dynamic "env" {
        for_each = local.common_env
        content {
          name  = env.key
          value = env.value
        }
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      startup_probe {
        http_get {
          path = "/healthz"
          port = 8080
        }
        initial_delay_seconds = 5
        period_seconds        = 5
        failure_threshold     = 12
        timeout_seconds       = 3
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  depends_on = [google_project_service.apis]
}

# ─── Cloud Run Job: nightly ingestion ────────────────────────────────────────
resource "google_cloud_run_v2_job" "ingest" {
  name                = "${var.service_name}-ingest"
  location            = var.region
  project             = var.app_project_id
  deletion_protection = false

  template {
    task_count = 1

    template {
      service_account = google_service_account.ingest.email
      timeout         = "10800s"
      max_retries     = 1

      containers {
        image   = local.image
        command = ["python", "-m", "ingestion.run_ingest"]

        dynamic "env" {
          for_each = local.common_env
          content {
            name  = env.key
            value = env.value
          }
        }

        env {
          name = "YOUTUBE_API_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.youtube_api_key.secret_id
              version = "latest"
            }
          }
        }

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.ingest_secret,
  ]
}

# ─── Cloud Scheduler: run ingestion nightly ──────────────────────────────────
resource "google_cloud_scheduler_job" "nightly_ingest" {
  name        = "${var.service_name}-nightly-ingest"
  project     = var.app_project_id
  region      = var.region
  schedule    = var.ingest_schedule
  time_zone   = "America/Toronto"
  description = "Ingest newly published OPSB meeting videos"

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.app_project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.ingest.name}:run"

    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.scheduler_invoker]
}
