"""
Retrieval tools — the agent's ONLY window onto the world.

Every result is drawn from the BigQuery corpus of allow-listed OPSB meeting
transcripts and carries a citation reference (S1, S2, ...) that the server
resolves to a YouTube link with a timestamp.
"""
import logging

from google.adk.tools import ToolContext
from google.cloud import bigquery

import config
from ingestion.chunk_embed import embed_texts
from ingestion.store import bq

log = logging.getLogger(__name__)

TOP_K = 8


def fmt_ts(sec: int) -> str:
    sec = int(sec or 0)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _next_ref(tool_context: ToolContext) -> str:
    n = int(tool_context.state.get("ref_counter", 0)) + 1
    tool_context.state["ref_counter"] = n
    return f"S{n}"


def _effective_years(tool_context: ToolContext, year: str) -> tuple[list[int], str | None]:
    ui_years = [int(y) for y in (tool_context.state.get("year_filter") or [])]
    if year and str(year).strip().isdigit():
        y = int(str(year).strip())
        if ui_years and y not in ui_years:
            return [], (
                f"The user's year filter in the app is set to {', '.join(map(str, ui_years))}, "
                f"which excludes {y}. Tell the user to change the year filter to search {y}."
            )
        return [y], None
    return ui_years, None


def _cite(tool_context: ToolContext, row, excerpt: str | None) -> dict:
    item = {
        "ref": _next_ref(tool_context),
        "meeting_id": row["video_id"],
        "meeting": row["title"],
        "date": str(row["meeting_date"]),
        "start_seconds": int(row.get("start_sec") or 0),
        "timestamp": fmt_ts(row.get("start_sec") or 0),
    }
    if row.get("speakers"):
        item["speakers"] = row["speakers"]
    if excerpt is not None:
        item["excerpt"] = excerpt
    return item


def search_meetings(query: str, tool_context: ToolContext, year: str = "") -> dict:
    """Semantic search over the transcripts of Ottawa Police Services Board meetings.

    Args:
        query: What to look for, phrased as a descriptive search (e.g. "2026 operating budget increase vote").
        year: Optional four-digit year ("2025" or "2026") to narrow the search. Leave empty for all years.

    Returns:
        A dict with "results": transcript excerpts, each with a citation "ref" (cite as [S#]),
        meeting title, date, timestamp and the spoken text.
    """
    years, problem = _effective_years(tool_context, year)
    if problem:
        return {"results": [], "note": problem}

    where, params = ["TRUE"], []
    if years:
        where.append("year IN UNNEST(@years)")
        params.append(bigquery.ArrayQueryParameter("years", "INT64", years))
    meeting = tool_context.state.get("meeting_filter")
    if meeting:
        where.append("video_id = @vid")
        params.append(bigquery.ScalarQueryParameter("vid", "STRING", meeting))

    qvec = embed_texts([query], "RETRIEVAL_QUERY")[0]
    params.append(bigquery.ArrayQueryParameter("qvec", "FLOAT64", list(qvec)))

    sql = f"""
    SELECT base.video_id, base.title, base.meeting_date, base.start_sec, base.speakers, base.text, distance
    FROM VECTOR_SEARCH(
      (SELECT * FROM `{config.table('chunks')}` WHERE {' AND '.join(where)}),
      'embedding',
      (SELECT @qvec AS embedding),
      top_k => {TOP_K},
      distance_type => 'COSINE'
    )
    ORDER BY distance
    """
    rows = list(bq().query(sql, job_config=bigquery.QueryJobConfig(query_parameters=params)).result())
    results = [_cite(tool_context, dict(r), r["text"]) for r in rows if r["distance"] < 0.75]
    if not results:
        return {"results": [], "note": "No relevant discussion was found in the indexed OPSB meetings."}
    return {"results": results}


def list_meetings(tool_context: ToolContext, year: str = "") -> dict:
    """List the OPSB meetings that are available, newest first.

    Args:
        year: Optional four-digit year ("2025" or "2026"). Leave empty for all available years.

    Returns:
        A dict with "meetings": title, date, duration and a citation "ref" for each meeting.
    """
    years, problem = _effective_years(tool_context, year)
    if problem:
        return {"meetings": [], "note": problem}
    where, params = "status = 'indexed'", []
    if years:
        where += " AND year IN UNNEST(@years)"
        params.append(bigquery.ArrayQueryParameter("years", "INT64", years))
    sql = f"""
    SELECT video_id, title, meeting_date, duration_sec, 0 AS start_sec
    FROM `{config.table('videos')}` WHERE {where}
    ORDER BY meeting_date DESC LIMIT 60
    """
    rows = bq().query(sql, job_config=bigquery.QueryJobConfig(query_parameters=params)).result()
    meetings = []
    for r in rows:
        item = _cite(tool_context, dict(r), None)
        item["duration"] = fmt_ts(r["duration_sec"])
        meetings.append(item)
    return {"meetings": meetings}


def read_transcript_window(meeting_id: str, start_seconds: int, tool_context: ToolContext) -> dict:
    """Read the transcript around a point in a meeting, to get fuller context (e.g. the discussion
    before/after an excerpt, motions, or vote results).

    Args:
        meeting_id: The meeting_id from a previous search result.
        start_seconds: Point in the meeting (seconds) to read around.

    Returns:
        A dict with "results": consecutive transcript excerpts with citation refs.
    """
    sql = f"""
    SELECT video_id, title, meeting_date, start_sec, speakers, text
    FROM `{config.table('chunks')}`
    WHERE video_id = @vid AND start_sec BETWEEN @lo AND @hi
    ORDER BY start_sec LIMIT 8
    """
    params = [
        bigquery.ScalarQueryParameter("vid", "STRING", meeting_id),
        bigquery.ScalarQueryParameter("lo", "INT64", max(0, int(start_seconds) - 180)),
        bigquery.ScalarQueryParameter("hi", "INT64", int(start_seconds) + 420),
    ]
    rows = bq().query(sql, job_config=bigquery.QueryJobConfig(query_parameters=params)).result()
    results = [_cite(tool_context, dict(r), r["text"]) for r in rows]
    if not results:
        return {"results": [], "note": "No transcript found for that meeting and time."}
    return {"results": results}
