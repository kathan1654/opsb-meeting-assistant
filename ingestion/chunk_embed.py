"""
Chunk timestamped utterances into ~90-second passages and embed them.
"""
import hashlib

from google.genai import types

import config
from ingestion.transcribe import client


def chunk_utterances(video: dict, utterances: list[dict]) -> list[dict]:
    chunks: list[dict] = []
    buf: list[dict] = []

    def flush():
        if not buf:
            return
        start = buf[0]["start_sec"]
        end = max(u["start_sec"] for u in buf) + 15
        lines = [f"{u['speaker']}: {u['text']}" for u in buf]
        speakers = sorted({u["speaker"] for u in buf if u["speaker"] != "Speaker"})
        cid = hashlib.sha1(f"{video['video_id']}:{start}".encode()).hexdigest()[:16]
        chunks.append(
            {
                "chunk_id": cid,
                "video_id": video["video_id"],
                "title": video["title"],
                "meeting_date": video["meeting_date"],
                "year": video["year"],
                "start_sec": int(start),
                "end_sec": int(end),
                "speakers": ", ".join(speakers),
                "text": "\n".join(lines),
            }
        )

    has_new = False
    for u in utterances:
        buf.append(u)
        has_new = True
        span = u["start_sec"] - buf[0]["start_sec"]
        size = sum(len(x["text"]) for x in buf)
        if span >= config.CHUNK_TARGET_SECONDS or size >= config.CHUNK_MAX_CHARS:
            flush()
            buf = [u] if len(u["text"]) < config.CHUNK_MAX_CHARS // 2 else []  # 1-utterance overlap
            has_new = False
    if buf and has_new:
        flush()

    # de-duplicate ids (overlap can produce identical start times)
    seen, unique = set(), []
    for c in chunks:
        if c["chunk_id"] not in seen:
            seen.add(c["chunk_id"])
            unique.append(c)
    return unique


def _embed_text(c: dict) -> str:
    return f"{c['title']} ({c['meeting_date']})\n{c['text']}"


def embed_texts(texts: list[str], task_type: str) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), 20):
        resp = client().models.embed_content(
            model=config.EMBED_MODEL,
            contents=texts[i : i + 20],
            config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=config.EMBED_DIM),
        )
        out.extend(e.values for e in resp.embeddings)
    return out


def embed_chunks(chunks: list[dict]) -> list[dict]:
    vectors = embed_texts([_embed_text(c) for c in chunks], "RETRIEVAL_DOCUMENT")
    for c, v in zip(chunks, vectors):
        c["embedding"] = list(v)
    return chunks
