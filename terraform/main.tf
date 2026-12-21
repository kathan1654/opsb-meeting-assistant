terraform {
  backend "gcs" {
    bucket = "gcp-app-infra-dev-tfstate"
    prefix = "terraform/state/opsb-meeting-assistant"
  }

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.45.2"
    }
  }

  required_version = ">= 1.5.0"
}

provider "google" {
  project = var.app_project_id
  region  = var.region
}

locals {
  image             = "${var.region}-docker.pkg.dev/${var.app_project_id}/${var.artifact_repo}/${var.service_name}:${var.image_tag}"
  transcript_bucket = "${var.app_project_id}-opsb-transcripts"
  dataset_id        = "opsb_meetings"
  deployer_sa       = "serviceAccount:cloudbuild-deployer@${var.cicd_project_id}.iam.gserviceaccount.com"

  common_env = {
    GOOGLE_GENAI_USE_VERTEXAI = "TRUE"
    GOOGLE_CLOUD_PROJECT      = var.app_project_id
    GOOGLE_CLOUD_LOCATION     = var.region
    GCP_PROJECT_ID            = var.app_project_id
    GCP_REGION                = var.region
    BQ_DATASET                = local.dataset_id
    TRANSCRIPT_BUCKET         = local.transcript_bucket
    YOUTUBE_PLAYLIST_ID       = var.youtube_playlist_id
    START_YEAR                = tostring(var.start_year)
    CHAT_MODEL                = var.chat_model
    TRANSCRIBE_MODEL          = var.transcribe_model
  }
}

# ─── Required APIs ───────────────────────────────────────────────────────────
resource "google_project_service" "apis" {
  for_each = toset([
    "aiplatform.googleapis.com",
    "bigquery.googleapis.com",
    "run.googleapis.com",
    "cloudscheduler.googleapis.com",
    "secretmanager.googleapis.com",
    "youtube.googleapis.com",
    "storage.googleapis.com",
  ])
  project            = var.app_project_id
  service            = each.value
  disable_on_destroy = false
}
