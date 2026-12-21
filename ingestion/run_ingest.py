"""
Ingestion entry point (Cloud Run Job, nightly; or run locally).

  python -m ingestion.run_ingest --dry-run          # list OPSB videos found, no cost
  python -m ingestion.run_ingest --limit 3          # ingest the 3 newest un-indexed meetings
  python -m ingestion.run_ingest --video-id XYZ     # (re)ingest one video
  python -m ingestion.run_ingest --reindex-cached   # re-chunk/embed cached transcripts only
"""
import argparse
import logging
import sys

import config
from ingestion import discover, store
from ingestion.chunk_embed import chunk_utterances, embed_chunks
from ingestion.transcribe import transcribe_video

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
for noisy in ("httpx", "google_genai.models", "urllib3"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("ingest")


def ingest_one(video: dict, force_transcribe: bool = False) -> int:
    cached = None if force_transcribe else store.load_transcript(video["video_id"])
    if cached:
        log.info("  using cached transcript (no Gemini cost)")
        utterances = cached["utterances"]
    else:
        utterances = transcribe_video(video["url"], video["duration_sec"])
        store.save_transcript(video, utterances)
    if not utterances:
        log.warning("  no speech found; skipping")
        return 0
    chunks = embed_chunks(chunk_utterances(video, utterances))
    store.replace_video(video, chunks)
    log.info("  indexed %s chunks", len(chunks))
    return len(chunks)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=config.MAX_VIDEOS_PER_RUN)
    p.add_argument("--video-id")
    p.add_argument("--force-transcribe", action="store_true")
    p.add_argument("--reindex-cached", action="store_true")
    args = p.parse_args(argv)

    videos = [v.to_dict() for v in discover.discover()]
    log.info("Found %s OPSB meeting videos since %s", len(videos), config.START_YEAR)

    if args.dry_run:
        total = 0
        for v in videos:
            total += v["duration_sec"]
            print(f"{v['meeting_date']}  {v['duration_sec'] // 60:>4} min  {v['video_id']}  {v['title']}")
        print(f"\n{len(videos)} videos, {total / 3600:.1f} hours total")
        return 0

    if args.video_id:
        todo = [v for v in videos if v["video_id"] == args.video_id]
        if not todo:
            log.error("Video %s is not an allow-listed OPSB meeting since %s", args.video_id, config.START_YEAR)
            return 1
    elif args.reindex_cached:
        todo = [v for v in videos if store.load_transcript(v["video_id"])]
    else:
        done = store.indexed_video_ids()
        todo = [v for v in videos if v["video_id"] not in done][: args.limit]

    log.info("%s video(s) to process", len(todo))
    failures = 0
    for i, v in enumerate(todo, 1):
        log.info("[%s/%s] %s  %s", i, len(todo), v["meeting_date"], v["title"])
        try:
            ingest_one(v, force_transcribe=args.force_transcribe)
        except Exception:  # noqa: BLE001
            failures += 1
            log.exception("  failed")
    log.info("Done. %s succeeded, %s failed", len(todo) - failures, failures)
    return 1 if failures and failures == len(todo) else 0


if __name__ == "__main__":
    sys.exit(main())
