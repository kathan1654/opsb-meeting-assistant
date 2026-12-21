"""
OPSB Meeting Assistant — FastAPI backend.
Wraps the ADK agent in a WebSocket API and serves the vanilla JS frontend.
"""
import asyncio
import logging
import re
import time
import uuid
from collections import defaultdict, deque
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import config  # noqa: F401  (sets Vertex AI env defaults)
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.cloud import bigquery
from google.genai import types

from assistant.agent import REFUSAL, root_agent
from assistant.tools import fmt_ts
from ingestion.store import bq

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("server")

APP_NAME = "opsb-meeting-assistant"
TORONTO = ZoneInfo("America/Toronto")

app = FastAPI(title="OPSB Meeting Assistant", docs_url=None, redoc_url=None)

session_service = InMemorySessionService()
runner = Runner(agent=root_agent, app_name=APP_NAME, session_service=session_service)


# ─── Security headers ────────────────────────────────────────────────────────
CSP = (
    "default-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; "
    "img-src 'self' https://i.ytimg.com data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


# ─── Abuse / cost protection (per instance) ──────────────────────────────────
_ip_hits: dict[str, deque] = defaultdict(deque)
_daily = {"day": date.today(), "count": 0}


def _client_ip(headers, fallback: str) -> str:
    fwd = headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else fallback


def _check_limits(ip: str) -> str | None:
    now = time.time()
    hits = _ip_hits[ip]
    while hits and now - hits[0] > 60:
        hits.popleft()
    if len(hits) >= config.RATE_LIMIT_PER_MINUTE:
        return "You're asking questions quickly. Please wait a minute and try again."
    today = date.today()
    if _daily["day"] != today:
        _daily.update(day=today, count=0)
    if _daily["count"] >= config.DAILY_QUESTION_CAP:
        return "The assistant has reached its daily question limit. Please try again tomorrow."
    hits.append(now)
    _daily["count"] += 1
    return None


# ─── Corpus metadata (cached) ────────────────────────────────────────────────
_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, ttl: int, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


def _load_meetings() -> list[dict]:
    rows = bq().query(
        f"""SELECT video_id, title, url, meeting_date, year, duration_sec, ingested_at
            FROM `{config.table('videos')}` WHERE status = 'indexed'
            ORDER BY meeting_date DESC"""
    ).result()
    return [
        {
            "id": r.video_id,
            "title": r.title,
            "url": r.url,
            "date": r.meeting_date.isoformat() if r.meeting_date else None,
            "year": r.year,
            "duration": fmt_ts(r.duration_sec),
            "ingested_at": r.ingested_at.isoformat() if r.ingested_at else None,
        }
        for r in rows
    ]


def meetings() -> list[dict]:
    return _cached("meetings", 600, _load_meetings)


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.get("/api/meetings")
async def api_meetings(year: str = Query(default="")):
    try:
        items = await asyncio.to_thread(meetings)
    except Exception:  # noqa: BLE001
        log.exception("meetings query failed")
        return JSONResponse({"meetings": [], "error": "unavailable"}, status_code=503)
    if year.isdigit():
        items = [m for m in items if m["year"] == int(year)]
    return {"meetings": items}


@app.get("/api/stats")
async def api_stats():
    try:
        items = await asyncio.to_thread(meetings)
    except Exception:  # noqa: BLE001
        return {"meeting_count": 0, "years": [], "last_updated": None}
    years = sorted({m["year"] for m in items if m["year"]}, reverse=True)
    last = max((m["ingested_at"] for m in items if m["ingested_at"]), default=None)
    return {"meeting_count": len(items), "years": years, "last_updated": last}


# ─── Grounding gate ──────────────────────────────────────────────────────────
_MULTI_REF = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)+)\]")
_REF = re.compile(r"\[S(\d+)\]")
_URL = re.compile(r"\(?https?://[^\s)]+\)?")


def ground_answer(text: str, ref_map: dict[str, dict]) -> tuple[str, list[dict], bool]:
    """Keep only citations that came from tool results; renumber them 1..n.
    Returns (answer, sources, grounded)."""
    text = _URL.sub("", text or "").strip()
    text = _MULTI_REF.sub(lambda m: "".join(f"[{x.strip()}]" for x in re.split(r"[,;]", m.group(1))), text)

    order: list[str] = []

    def repl(m):
        ref = f"S{m.group(1)}"
        if ref not in ref_map:
            return ""
        if ref not in order:
            order.append(ref)
        return f"[{order.index(ref) + 1}]"

    text = _REF.sub(repl, text)
    sources = []
    for i, ref in enumerate(order, 1):
        s = ref_map[ref]
        sources.append(
            {
                "n": i,
                "meeting": s["meeting"],
                "date": s["date"],
                "timestamp": s["timestamp"],
                "url": f"https://www.youtube.com/watch?v={s['meeting_id']}&t={s['start_seconds']}s",
                "video_id": s["meeting_id"],
                "speakers": s.get("speakers", ""),
                "excerpt": (s.get("excerpt") or "")[:400],
            }
        )
    is_refusal = text.startswith(REFUSAL[:40])
    if not sources and not is_refusal:
        return REFUSAL, [], False
    return text, sources, bool(sources)


def _year_label(years: list[int]) -> str:
    return ", ".join(map(str, years)) if years else "All available years"


# ─── WebSocket chat ──────────────────────────────────────────────────────────
@app.websocket("/ws/chat")
async def ws_chat(ws: WebSocket):
    await ws.accept()
    ip = _client_ip(ws.headers, ws.client.host if ws.client else "unknown")
    user_id = f"web-{uuid.uuid4().hex[:8]}"
    session_id = uuid.uuid4().hex
    ref_map: dict[str, dict] = {}
    await session_service.create_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id,
        state={"ref_counter": 0, "year_filter": [], "year_filter_label": _year_label([]),
               "meeting_filter": "", "today": ""},
    )

    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("type") != "ask":
                continue
            question = str(msg.get("question", "")).strip()[: config.MAX_QUESTION_CHARS]
            if not question:
                continue
            limited = _check_limits(ip)
            if limited:
                await ws.send_json({"type": "error", "text": limited})
                continue

            try:
                corpus = await asyncio.to_thread(meetings)
            except Exception:  # noqa: BLE001
                corpus = []
            valid_years = {m["year"] for m in corpus}
            years = sorted({int(y) for y in msg.get("years", []) if str(y).isdigit() and int(y) in valid_years})
            meeting_id = str(msg.get("meeting_id") or "")
            if meeting_id and meeting_id not in {m["id"] for m in corpus}:
                meeting_id = ""
            state_delta = {
                "year_filter": years,
                "year_filter_label": _year_label(years),
                "meeting_filter": meeting_id,
                "today": datetime.now(TORONTO).strftime("%B %d, %Y"),
            }

            await ws.send_json({"type": "status", "text": "Reviewing the question"})
            final_text = ""
            try:
                async for event in runner.run_async(
                    user_id=user_id,
                    session_id=session_id,
                    new_message=types.Content(role="user", parts=[types.Part(text=question)]),
                    state_delta=state_delta,
                ):
                    for call in event.get_function_calls() or []:
                        label = {
                            "search_meetings": "Searching meeting transcripts",
                            "list_meetings": "Checking the list of meetings",
                            "read_transcript_window": "Reading the surrounding discussion",
                        }.get(call.name, "Working")
                        q = (call.args or {}).get("query")
                        await ws.send_json({"type": "status", "text": f"{label}" + (f": “{q}”" if q else "")})
                    for resp in event.get_function_responses() or []:
                        payload = resp.response or {}
                        for item in (payload.get("results") or []) + (payload.get("meetings") or []):
                            if isinstance(item, dict) and item.get("ref"):
                                ref_map[item["ref"]] = item
                    if event.is_final_response() and event.content and event.content.parts:
                        final_text += "".join(
                            p.text for p in event.content.parts if p.text and not getattr(p, "thought", False)
                        )
            except Exception:  # noqa: BLE001
                log.exception("agent run failed")
                await ws.send_json({"type": "error", "text": "Something went wrong while answering. Please try again."})
                continue

            answer, sources, grounded = ground_answer(final_text, ref_map)
            await ws.send_json({"type": "answer", "text": answer, "sources": sources, "grounded": grounded})
    except WebSocketDisconnect:
        pass
    finally:
        try:
            await session_service.delete_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
        except Exception:  # noqa: BLE001
            pass


# ─── Frontend ────────────────────────────────────────────────────────────────
frontend_dir = Path(__file__).parent / "frontend"


@app.get("/")
async def index():
    return FileResponse(frontend_dir / "index.html")


@app.get("/about")
async def about():
    return FileResponse(frontend_dir / "about.html")


app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")
