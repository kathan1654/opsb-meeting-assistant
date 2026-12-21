"""
Transcribe a public YouTube meeting video with Gemini on Vertex AI.

Cost controls:
  * cheapest capable model (gemini-2.5-flash-lite by default)
  * very low frame rate + low media resolution (audio drives the transcript)
  * thinking disabled
  * results cached in GCS so a video is never paid for twice
"""
import json
import logging
import re
import time

from google import genai
from google.genai import types
from pydantic import BaseModel

import config

log = logging.getLogger(__name__)

_client: genai.Client | None = None


def client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client(vertexai=True, project=config.PROJECT_ID, location=config.REGION)
    return _client


class Utterance(BaseModel):
    t: str  # timestamp from start of clip, e.g. "12:34" or "1:02:03"
    speaker: str
    text: str


PROMPT = """You are a professional court-style transcriptionist.
Transcribe the spoken audio in this clip of a public Ottawa Police Services Board meeting.

Rules:
- Transcribe what is said faithfully. Do NOT summarise, interpret or add information.
- Remove only filler words (um, uh) and false starts.
- Group speech into utterances of at most ~30 seconds each.
- "t" is the time the utterance starts, measured from the START OF THIS CLIP, formatted M:SS or H:MM:SS.
- "speaker": use the name and/or role only when it is stated or clearly shown (e.g. "Chair", "Chief of Police", "Councillor Smith", "Public delegate"). Otherwise use "Speaker".
- If French is spoken, write the English translation prefixed with "[Translated from French] ".
- Skip silence, music, and recess breaks. If there is no speech at all, return an empty list.
"""


def parse_ts(value: str) -> int:
    value = (value or "").strip()
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return int(float(value))
    parts = [int(float(p)) for p in re.findall(r"\d+(?:\.\d+)?", value)]
    sec = 0
    for p in parts[-3:]:
        sec = sec * 60 + p
    return sec


def _transcribe_window(url: str, start: int, end: int) -> list[dict]:
    video_part = types.Part(
        file_data=types.FileData(file_uri=url, mime_type="video/*"),
        video_metadata=types.VideoMetadata(
            start_offset=f"{start}s",
            end_offset=f"{end}s",
            fps=config.VIDEO_FPS,
        ),
    )
    cfg = types.GenerateContentConfig(
        temperature=0.0,
        max_output_tokens=65535,
        response_mime_type="application/json",
        response_schema=list[Utterance],
        media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
        thinking_config=types.ThinkingConfig(thinking_budget=0),
    )
    resp = client().models.generate_content(
        model=config.TRANSCRIBE_MODEL,
        contents=[types.Content(role="user", parts=[video_part, types.Part(text=PROMPT)])],
        config=cfg,
    )
    usage = resp.usage_metadata
    if usage:
        log.info(
            "  window %ss-%ss tokens in=%s out=%s",
            start, end, usage.prompt_token_count, usage.candidates_token_count,
        )
    raw = json.loads(resp.text or "[]")
    items = [Utterance(**u) for u in raw if u.get("text")]
    if not items:
        return []

    secs = [parse_ts(u.t) for u in items]
    # Gemini may return timestamps relative to the clip or to the full video.
    absolute = start > 0 and min(secs) >= start - 60 and max(secs) <= end + 120
    out = []
    for u, s in zip(items, secs):
        abs_s = s if absolute else start + s
        abs_s = max(start, min(abs_s, end))
        out.append({"start_sec": abs_s, "speaker": u.speaker.strip() or "Speaker", "text": u.text.strip()})
    return out


def transcribe_window_safe(url: str, start: int, end: int, depth: int = 0) -> list[dict]:
    """Transcribe a window; on failure (e.g. truncated JSON) retry, then split in halves."""
    for attempt in range(2):
        try:
            return _transcribe_window(url, start, end)
        except Exception as e:  # noqa: BLE001
            log.warning("  window %s-%s failed (attempt %s): %s", start, end, attempt + 1, e)
            time.sleep(5 * (attempt + 1))
    if depth < 2 and end - start > 300:
        mid = (start + end) // 2
        return transcribe_window_safe(url, start, mid, depth + 1) + transcribe_window_safe(url, mid, end, depth + 1)
    raise RuntimeError(f"Could not transcribe {url} [{start}-{end}]")


def transcribe_video(url: str, duration_sec: int) -> list[dict]:
    utterances: list[dict] = []
    start = 0
    while start < duration_sec:
        end = min(start + config.SEGMENT_SECONDS, duration_sec)
        log.info("  transcribing %s [%s-%s]", url, start, end)
        utterances.extend(transcribe_window_safe(url, start, end))
        start = end
    utterances.sort(key=lambda u: u["start_sec"])
    return utterances
