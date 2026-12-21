variable "app_project_id" {
  description = "GCP project for deploying the application"
  type        = string
  default     = "gcp-app-infra-dev"
}

variable "cicd_project_id" {
  description = "GCP project for CI/CD resources"
  type        = string
  default     = "gcp-cicd-infra-auth"
}

variable "region" {
  description = "GCP region for deployment (Canadian data residency)"
  type        = string
  default     = "northamerica-northeast1"
}

variable "service_name" {
  description = "Cloud Run service name (also the image name)"
  type        = string
  default     = "opsb-meeting-assistant"
}

variable "artifact_repo" {
  description = "Existing Artifact Registry Docker repository"
  type        = string
  default     = "policing-dashboard"
}

variable "image_tag" {
  description = "Docker image tag for the deployment"
  type        = string
  default     = "latest"
}

variable "start_year" {
  description = "Only meetings from this year onward are ingested"
  type        = number
  default     = 2025
}

variable "youtube_playlist_id" {
  description = "Dedicated YouTube playlist ID for OPSB meetings"
  type        = string
  default     = "PLfItBIIh0Dr42yQ4F6PqlsEJeHmT_A4vR"
}

variable "chat_model" {
  description = "Gemini model used to answer questions"
  type        = string
  default     = "gemini-2.5-flash"
}

variable "transcribe_model" {
  description = "Gemini model used to transcribe meeting videos"
  type        = string
  default     = "gemini-2.5-flash-lite"
}

variable "ingest_schedule" {
  description = "Cron schedule (America/Toronto) for nightly ingestion"
  type        = string
  default     = "0 2 * * *"
}

variable "billing_account_id" {
  description = "Billing account ID for the budget alert (leave empty to skip creating the budget)"
  type        = string
  default     = ""
}

variable "monthly_budget_cad" {
  description = "Monthly budget alert threshold"
  type        = number
  default     = 10
}
