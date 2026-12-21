"""
Storage helpers: transcript cache (GCS or local) and BigQuery writes.
"""
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from google.cloud import bigquery

import config

log = logging.getLogger(__name__)
LOCAL_DIR = Path(__file__).resolve().parent.parent / "data" / "transcripts"

_bq: bigquery.Client | None = None


def bq() -> bigquery.Client:
    global _bq
    if _bq is None:
        _bq = bigquery.Client(project=config.PROJECT_ID, location=config.BQ_LOCATION)
    return _bq


# ─── Transcript cache ────────────────────────────────────────────────────────
def _blob(video_id: str):
    from google.cloud import storage

    return storage.Client(project=config.PROJECT_ID).bucket(config.TRANSCRIPT_BUCKET).blob(
        f"transcripts/{video_id}.json"
    )


def load_transcript(video_id: str) -> dict | None:
    if config.TRANSCRIPT_BUCKET:
        b = _blob(video_id)
        return json.loads(b.download_as_text()) if b.exists() else None
    p = LOCAL_DIR / f"{video_id}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save_transcript(video: dict, utterances: list[dict]) -> None:
    doc = {
        "video": video,
        "model": config.TRANSCRIBE_MODEL,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "utterances": utterances,
    }
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    if config.TRANSCRIPT_BUCKET:
        _blob(video["video_id"]).upload_from_string(text, content_type="application/json")
    else:
        LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        (LOCAL_DIR / f"{video['video_id']}.json").write_text(text, encoding="utf-8")


# ─── BigQuery ────────────────────────────────────────────────────────────────
def indexed_video_ids() -> set[str]:
    rows = bq().query(f"SELECT video_id FROM `{config.table('videos')}` WHERE status = 'indexed'").result()
    return {r.video_id for r in rows}


def _load(table: str, rows: list[dict]) -> None:
    if not rows:
        return
    tbl = bq().get_table(config.table(table))
    job = bq().load_table_from_json(
        rows,
        tbl,
        job_config=bigquery.LoadJobConfig(
            schema=tbl.schema,
            write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        ),
    )
    job.result()


def _delete_video_rows(video_id: str) -> None:
    params = [bigquery.ScalarQueryParameter("vid", "STRING", video_id)]
    cfg = bigquery.QueryJobConfig(query_parameters=params)
    bq().query(
        f"DELETE FROM `{config.table('chunks')}` WHERE video_id = @vid;"
        f"DELETE FROM `{config.table('videos')}` WHERE video_id = @vid;",
        job_config=cfg,
    ).result()


def replace_video(video: dict, chunks: list[dict]) -> None:
    """Idempotently (re)write a video and its chunks."""
    _delete_video_rows(video["video_id"])
    _load("chunks", chunks)
    row = {
        "video_id": video["video_id"],
        "title": video["title"],
        "url": video["url"],
        "published_at": video["published_at"],
        "meeting_date": video["meeting_date"],
        "year": video["year"],
        "duration_sec": video["duration_sec"],
        "chunk_count": len(chunks),
        "status": "indexed",
        "ingested_at": datetime.now(timezone.utc).isoformat(),
    }
    _load("videos", [row])
