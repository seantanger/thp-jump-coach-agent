"""The transcript library by chunk id, video and time: source links, reading on around a chunk, and the text a plan is
written from. No search index needed."""

from __future__ import annotations

from functools import lru_cache
from typing import Iterable

from src.kb.paths import load_chunks
from src.tools import retrieval_config


@lru_cache(maxsize=4)
def chunks_by_id(method: str) -> dict[str, dict]:
    return {c["chunk_id"]: c for c in load_chunks(method)}


def chunk_meta(ids: Iterable[str], method: str | None = None) -> dict[str, dict]:
    """{chunk_id: {channel, title, timestamp, url_t}} for the IDs that exist."""
    chunks = chunks_by_id(method or retrieval_config()["method"])
    return {cid: {"channel": chunks[cid]["channel_name"], "title": chunks[cid]["title"],
                  "timestamp": chunks[cid]["timestamp"], "url_t": chunks[cid]["url_t"]}
            for cid in ids if cid in chunks}


def chunk_texts(ids: Iterable[str], method: str | None = None) -> dict[str, str]:
    """{chunk_id: text} for the IDs that exist (the Verifier's evidence)."""
    chunks = chunks_by_id(method or retrieval_config()["method"])
    return {cid: chunks[cid]["text"] for cid in ids if cid in chunks}


@lru_cache(maxsize=4)
def _by_video(method: str) -> dict[str, list[dict]]:
    videos: dict[str, list[dict]] = {}
    for c in sorted(chunks_by_id(method).values(), key=lambda c: c["start"]):
        videos.setdefault(c["video_id"], []).append(c)
    return videos


def around(video_id: str, seconds: float, before: int, after: int) -> list[dict]:
    """The chunk of a video playing at a time, with the ones before and after it; [] if there is no such video."""
    chunks = _by_video(retrieval_config()["method"]).get(video_id, [])
    at = max((i for i, c in enumerate(chunks) if c["start"] <= seconds + 1), default=0)
    return chunks[max(0, at - before):at + after + 1]


def covering(spans) -> list[str]:
    """Ids of the chunks that overlap these time ranges (objects with video_id, start, end), in order, once each."""
    videos = _by_video(retrieval_config()["method"])
    return list(dict.fromkeys(c["chunk_id"] for s in spans for c in videos.get(s.video_id, [])
                              if c["start"] < s.end and c["end"] > s.start))


def _grouped(ids: Iterable[str], line) -> str:
    chunks, out, last = chunks_by_id(retrieval_config()["method"]), [], None
    for c in sorted((chunks[i] for i in set(ids) if i in chunks), key=lambda c: (c["video_id"], c["start"])):
        if c["video_id"] != last:
            out.append(f"\n# Video {c['video_id']}: {c['title']} ({c['upload_date']})")
            last = c["video_id"]
        out.append(line(c))
    return "\n".join(out)


def passages(ids: Iterable[str]) -> str:
    """The text of these chunks, grouped by video in time order: what a plan is written from."""
    return _grouped(ids, lambda c: f"\n## [{c['chunk_id']}] {c['timestamp']}\n{c['text']}")


def source_index(ids: Iterable[str]) -> str:
    """One line per chunk with how it begins, grouped by video: what a plan cites, without the text."""
    return _grouped(ids, lambda c: f"- [{c['chunk_id']}] {c['timestamp']} {' '.join(c['text'].split()[:12])}...")
