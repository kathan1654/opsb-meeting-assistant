output "app_url" {
  description = "URL of the deployed OPSB Meeting Assistant"
  value       = google_cloud_run_v2_service.web.uri
}

output "service_name" {
  value = google_cloud_run_v2_service.web.name
}

output "ingest_job_name" {
  value = google_cloud_run_v2_job.ingest.name
}

output "transcript_bucket" {
  value = google_storage_bucket.transcripts.name
}

output "image_path" {
  value = local.image
}
