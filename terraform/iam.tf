# ─── Service accounts (least privilege) ──────────────────────────────────────
resource "google_service_account" "web" {
  account_id   = "opsb-web"
  display_name = "OPSB Meeting Assistant - web service"
  project      = var.app_project_id
}

resource "google_service_account" "ingest" {
  account_id   = "opsb-ingest"
  display_name = "OPSB Meeting Assistant - ingestion job"
  project      = var.app_project_id
}

resource "google_service_account" "scheduler" {
  account_id   = "opsb-scheduler"
  display_name = "OPSB Meeting Assistant - nightly trigger"
  project      = var.app_project_id
}

# Project-level roles
resource "google_project_iam_member" "web_roles" {
  for_each = toset(["roles/aiplatform.user", "roles/bigquery.jobUser"])
  project  = var.app_project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.web.email}"
}

resource "google_project_iam_member" "ingest_roles" {
  for_each = toset(["roles/aiplatform.user", "roles/bigquery.jobUser"])
  project  = var.app_project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.ingest.email}"
}

# Dataset-level: web reads, ingest writes
resource "google_bigquery_dataset_iam_member" "web_viewer" {
  project    = var.app_project_id
  dataset_id = google_bigquery_dataset.opsb.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.web.email}"
}

resource "google_bigquery_dataset_iam_member" "ingest_editor" {
  project    = var.app_project_id
  dataset_id = google_bigquery_dataset.opsb.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.ingest.email}"
}

# Transcript bucket: ingest only
resource "google_storage_bucket_iam_member" "ingest_bucket" {
  bucket = google_storage_bucket.transcripts.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.ingest.email}"
}

# YouTube API key secret: ingest only
resource "google_secret_manager_secret_iam_member" "ingest_secret" {
  project   = var.app_project_id
  secret_id = google_secret_manager_secret.youtube_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.ingest.email}"
}

# Scheduler may start the ingestion job
resource "google_cloud_run_v2_job_iam_member" "scheduler_invoker" {
  project  = var.app_project_id
  location = var.region
  name     = google_cloud_run_v2_job.ingest.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

# CI/CD deployer may deploy workloads that run as these service accounts
resource "google_service_account_iam_member" "deployer_act_as" {
  for_each = {
    web       = google_service_account.web.name
    ingest    = google_service_account.ingest.name
    scheduler = google_service_account.scheduler.name
  }
  service_account_id = each.value
  role               = "roles/iam.serviceAccountUser"
  member             = local.deployer_sa
}

# ─── Public access to the web app ────────────────────────────────────────────
resource "google_cloud_run_v2_service_iam_member" "public_access" {
  project  = var.app_project_id
  location = var.region
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service_iam_member" "cloudbuild_deployer" {
  project  = var.app_project_id
  location = var.region
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.developer"
  member   = local.deployer_sa
}
