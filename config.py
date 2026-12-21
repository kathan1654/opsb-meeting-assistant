"""
Central configuration for the OPSB Meeting Assistant.
All values can be overridden with environment variables (see .env / Terraform).
"""
import os

from dotenv import load_dotenv

load_dotenv()

# ─── GCP ─────────────────────────────────────────────────────────────────────
PROJECT_ID = os.getenv("GCP_PROJECT_ID", "gcp-app-infra-dev")
REGION = os.getenv("GCP_REGION", "northamerica-northeast1")
BQ_DATASET = os.getenv("BQ_DATASET", "opsb_meetings")
BQ_LOCATION = os.getenv("BQ_LOCATION", REGION)
# Empty bucket => transcripts are cached locally under ./data/transcripts
TRANSCRIPT_BUCKET = os.getenv("TRANSCRIPT_BUCKET", "")

# Make sure the google-genai SDK (used by ADK and our tools) targets Vertex AI in Canada.
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "TRUE")
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", PROJECT_ID)
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", REGION)

# ─── Source restriction ──────────────────────────────────────────────────────
# When YOUTUBE_PLAYLIST_ID is set, ONLY videos from that playlist are ingested.
# Otherwise, falls back to scanning YOUTUBE_CHANNEL_HANDLE with OPSB_TITLE_PATTERN.
YOUTUBE_PLAYLIST_ID = os.getenv("YOUTUBE_PLAYLIST_ID", "PLfItBIIh0Dr42yQ4F6PqlsEJeHmT_A4vR")
YOUTUBE_CHANNEL_HANDLE = os.getenv("YOUTUBE_CHANNEL_HANDLE", "ottcitycouncil")
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")
OPSB_TITLE_PATTERN = os.getenv(
    "OPSB_TITLE_PATTERN",
    r"police\s+services?\s+board|commission\s+de\s+services\s+policiers",
)
START_YEAR = int(os.getenv("START_YEAR", "2025"))

# ─── Models (cost-optimised) ─────────────────────────────────────────────────
TRANSCRIBE_MODEL = os.getenv("TRANSCRIBE_MODEL", "gemini-2.5-flash-lite")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gemini-2.5-flash")
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-005")
EMBED_DIM = int(os.getenv("EMBED_DIM", "768"))

# ─── Ingestion ───────────────────────────────────────────────────────────────
SEGMENT_SECONDS = int(os.getenv("SEGMENT_SECONDS", "2700"))  # 45 min
VIDEO_FPS = float(os.getenv("VIDEO_FPS", "0.05"))  # ~1 frame / 20s — audio drives the transcript
MAX_VIDEOS_PER_RUN = int(os.getenv("MAX_VIDEOS_PER_RUN", "10"))
CHUNK_TARGET_SECONDS = int(os.getenv("CHUNK_TARGET_SECONDS", "90"))
CHUNK_MAX_CHARS = int(os.getenv("CHUNK_MAX_CHARS", "1800"))

# ─── Abuse / cost protection (per Cloud Run instance) ────────────────────────
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "6"))
DAILY_QUESTION_CAP = int(os.getenv("DAILY_QUESTION_CAP", "500"))
MAX_QUESTION_CHARS = int(os.getenv("MAX_QUESTION_CHARS", "600"))


def table(name: str) -> str:
    return f"{PROJECT_ID}.{BQ_DATASET}.{name}"
