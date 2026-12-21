# ─── BigQuery: meeting corpus (the ONLY knowledge source of the agent) ───────
resource "google_bigquery_dataset" "opsb" {
  dataset_id  = local.dataset_id
  project     = var.app_project_id
  location    = var.region
  description = "Transcripts of Ottawa Police Services Board meetings (YouTube) used by the OPSB Meeting Assistant"

  depends_on = [google_project_service.apis]
}

resource "google_bigquery_table" "videos" {
  dataset_id          = google_bigquery_dataset.opsb.dataset_id
  table_id            = "videos"
  project             = var.app_project_id
  deletion_protection = false
  description         = "Allow-listed OPSB meeting videos"

  schema = jsonencode([
    { name = "video_id", type = "STRING", mode = "REQUIRED" },
    { name = "title", type = "STRING", mode = "NULLABLE" },
    { name = "url", type = "STRING", mode = "NULLABLE" },
    { name = "published_at", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "meeting_date", type = "DATE", mode = "NULLABLE" },
    { name = "year", type = "INT64", mode = "NULLABLE" },
    { name = "duration_sec", type = "INT64", mode = "NULLABLE" },
    { name = "chunk_count", type = "INT64", mode = "NULLABLE" },
    { name = "status", type = "STRING", mode = "NULLABLE" },
    { name = "ingested_at", type = "TIMESTAMP", mode = "NULLABLE" },
  ])
}

resource "google_bigquery_table" "chunks" {
  dataset_id          = google_bigquery_dataset.opsb.dataset_id
  table_id            = "chunks"
  project             = var.app_project_id
  deletion_protection = false
  description         = "Timestamped transcript chunks with embeddings"

  clustering = ["year", "video_id"]

  schema = jsonencode([
    { name = "chunk_id", type = "STRING", mode = "REQUIRED" },
    { name = "video_id", type = "STRING", mode = "REQUIRED" },
    { name = "title", type = "STRING", mode = "NULLABLE" },
    { name = "meeting_date", type = "DATE", mode = "NULLABLE" },
    { name = "year", type = "INT64", mode = "NULLABLE" },
    { name = "start_sec", type = "INT64", mode = "NULLABLE" },
    { name = "end_sec", type = "INT64", mode = "NULLABLE" },
    { name = "speakers", type = "STRING", mode = "NULLABLE" },
    { name = "text", type = "STRING", mode = "NULLABLE" },
    { name = "embedding", type = "FLOAT64", mode = "REPEATED" },
  ])
}

# ─── Cloud Storage: raw transcripts (cache, so videos are never paid for twice)
resource "google_storage_bucket" "transcripts" {
  name                        = local.transcript_bucket
  project                     = var.app_project_id
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  depends_on = [google_project_service.apis]
}

# ─── Secret Manager: YouTube Data API key (value added out-of-band) ─────────
resource "google_secret_manager_secret" "youtube_api_key" {
  secret_id = "opsb-youtube-api-key"
  project   = var.app_project_id

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.apis]
}
