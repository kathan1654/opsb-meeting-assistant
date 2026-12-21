"""
Discover OPSB meeting videos on the City of Ottawa YouTube channel.

Uses the YouTube Data API v3 with cheap quota calls only:
  channels.list (1 unit) -> uploads playlist
  playlistItems.list (1 unit / 50 videos)
  videos.list (1 unit / 50 videos) for duration + live-stream start time
"""
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

import config

API = "https://www.googleapis.com/youtube/v3"
TORONTO = ZoneInfo("America/Toronto")
_TITLE_RE = re.compile(config.OPSB_TITLE_PATTERN, re.IGNORECASE)


@dataclass
class Video:
    video_id: str
    title: str
    url: str
    published_at: str  # RFC3339 UTC
    meeting_date: str  # YYYY-MM-DD (America/Toronto)
    year: int
    duration_sec: int

    def to_dict(self) -> dict:
        return asdict(self)


def _get(path: str, **params) -> dict:
    if not config.YOUTUBE_API_KEY:
        raise RuntimeError("YOUTUBE_API_KEY is not set")
    params["key"] = config.YOUTUBE_API_KEY
    r = requests.get(f"{API}/{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def parse_iso_duration(value: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not m:
        return 0
    d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def is_opsb_title(title: str) -> bool:
    return bool(_TITLE_RE.search(title or ""))


def uploads_playlist_id(handle: str = config.YOUTUBE_CHANNEL_HANDLE) -> str:
    data = _get("channels", part="contentDetails", forHandle=handle)
    items = data.get("items") or []
    if not items:
        raise RuntimeError(f"YouTube channel @{handle} not found")
    return items[0]["contentDetails"]["relatedPlaylists"]["uploads"]


def discover(
    start_year: int = config.START_YEAR,
    playlist_id: str = config.YOUTUBE_PLAYLIST_ID,
) -> list[Video]:
    """Return OPSB meeting videos published on/after Jan 1 of start_year, newest first.

    When playlist_id is set, reads exclusively from that playlist (the allow-list).
    Otherwise scans the channel uploads playlist and filters by OPSB_TITLE_PATTERN.
    """
    use_explicit_playlist = bool(playlist_id)
    playlist = playlist_id if use_explicit_playlist else uploads_playlist_id()
    cutoff = datetime(start_year, 1, 1, tzinfo=TORONTO)
    candidate_ids: list[str] = []
    seen_ids: set[str] = set()
    page_token = None
    stale_pages = 0

    while True:
        data = _get(
            "playlistItems",
            part="snippet,contentDetails",
            playlistId=playlist,
            maxResults=50,
            pageToken=page_token or "",
        )
        page_has_recent = False
        for item in data.get("items", []):
            sn = item["snippet"]
            vid = item["contentDetails"].get("videoId")
            if not vid or vid in seen_ids:
                continue
            published = item["contentDetails"].get("videoPublishedAt") or sn.get("publishedAt")
            if not published:
                continue
            if datetime.fromisoformat(published.replace("Z", "+00:00")) >= cutoff:
                page_has_recent = True
                if use_explicit_playlist or is_opsb_title(sn.get("title", "")):
                    seen_ids.add(vid)
                    candidate_ids.append(vid)
        page_token = data.get("nextPageToken")
        if not page_token:
            break
        if not use_explicit_playlist:
            # The uploads playlist is (almost) reverse-chronological; stop after two
            # consecutive pages with nothing newer than the cutoff.
            stale_pages = 0 if page_has_recent else stale_pages + 1
            if stale_pages >= 2:
                break

    videos: list[Video] = []
    for i in range(0, len(candidate_ids), 50):
        batch = candidate_ids[i : i + 50]
        data = _get(
            "videos",
            part="snippet,contentDetails,liveStreamingDetails,status",
            id=",".join(batch),
        )
        for v in data.get("items", []):
            sn = v["snippet"]
            if sn.get("liveBroadcastContent") in ("live", "upcoming"):
                continue  # not finished yet; picked up on a later night
            if v.get("status", {}).get("privacyStatus") != "public":
                continue
            duration = parse_iso_duration(v["contentDetails"].get("duration", ""))
            if duration < 120:
                continue
            started = (v.get("liveStreamingDetails") or {}).get("actualStartTime") or sn["publishedAt"]
            local = datetime.fromisoformat(started.replace("Z", "+00:00")).astimezone(TORONTO)
            if local < cutoff:
                continue
            videos.append(
                Video(
                    video_id=v["id"],
                    title=sn["title"],
                    url=f"https://www.youtube.com/watch?v={v['id']}",
                    published_at=sn["publishedAt"],
                    meeting_date=local.date().isoformat(),
                    year=local.year,
                    duration_sec=duration,
                )
            )
    videos.sort(key=lambda x: x.meeting_date, reverse=True)
    return videos


if __name__ == "__main__":
    for v in discover():
        print(f"{v.meeting_date}  {v.duration_sec // 60:>4} min  {v.video_id}  {v.title}")
