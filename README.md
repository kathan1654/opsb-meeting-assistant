# OPSB Meeting Assistant

An agentic Q&A application for public meetings of the **Ottawa Police Services Board (OPSB)**. Answers are grounded **strictly** in transcripts of OPSB meeting videos from the City of Ottawa YouTube channel (`@ottcitycouncil`), with timestamped citations back to the recordings.

## Architecture
- **Frontend**: Vanilla HTML/CSS/JS with a light, high-contrast civic theme, year filter (`All years / 2026 / 2025`), and meeting scope selector.
- **Backend**: FastAPI + WebSocket (`server.py`) wrapping a Google ADK agent (`assistant/agent.py`) on `gemini-2.5-flash`.
- **Grounding**: The agent has no web tools; it can only call `search_meetings`, `list_meetings`, and `read_transcript_window` against BigQuery (`opsb_meetings`). A post-generation gate in `server.py` strips unverified links/citations and enforces refusal when no transcript sources support an answer.
- **Ingestion**: `ingestion/run_ingest.py` discovers OPSB videos from the dedicated YouTube playlist (`PLfItBIIh0Dr42yQ4F6PqlsEJeHmT_A4vR`, 2025+) via the YouTube Data API v3, transcribes them in 45-minute segments using `gemini-2.5-flash-lite`, caches raw transcripts in GCS, chunks and embeds with `text-embedding-005`, and loads them into BigQuery.
- **Data residency**: Everything runs in `northamerica-northeast1` (Montreal, Canada).
- **Infra & CI/CD**: Terraform (`terraform/`) + Cloud Build (`cloudbuild-plan.yaml`, `cloudbuild-apply.yaml`) deploying to Cloud Run (service + nightly ingestion job via Cloud Scheduler).

## Local Setup

1. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
2. Fill in `.env` (copy from `.env.example`) and add your `YOUTUBE_API_KEY`.
3. Authenticate with Google Cloud:
   ```powershell
   gcloud auth application-default login
   ```
4. Preview OPSB meetings (free, no Gemini cost):
   ```powershell
   python -m ingestion.run_ingest --dry-run
   ```
5. Ingest 3 meetings to test quality:
   ```powershell
   python -m ingestion.run_ingest --limit 3
   ```
6. Start the web app locally:
   ```powershell
   uvicorn server:app --reload --port 8080
   ```
   Open http://localhost:8080.

## Running Tests
```powershell
python -m unittest discover -s tests -v
```

## Deployment Notes
- Store the YouTube Data API v3 key in Secret Manager:
  ```powershell
  echo -n "YOUR_API_KEY" | gcloud secrets versions add opsb-youtube-api-key --data-file=- --project=gcp-app-infra-dev
  ```
- Connect GitHub repo `kathan1654/opsb-meeting-assistant` to Cloud Build triggers in `gcp-cicd-infra-auth` pointing to `cloudbuild-plan.yaml` (on PR) and `cloudbuild-apply.yaml` (on push to `main`).
