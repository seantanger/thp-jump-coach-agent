# Working with the athlete's training

Follow the jump-coach-agent harness by hand when the API agents cannot run.

- Answer training questions from the transcripts only (`src.kb.search.search`, method "charsplit_matched"; do not rebuild indexes). Cite chunk_id, video title, mm:ss and a youtu.be link. Prefer 2026 videos, flag disagreements, label inference.
- A report of what the athlete did or felt is logged with `add_entry` in `jump-coach-agent/src/planner/log.py` (data/athlete/log.jsonl). Never edit a past plan day for a report. Never log a question or a request.
- A change to future days is shown to the athlete as a draft first. Save it only after they say yes, as a new version with `save_program` (versions are never overwritten). Check `latest_version()` first and build on the newest file.
- When rolling a week forward, change only what the template's progression needs. Copy other sessions and their cites.
- Run Python with `uv run python` from `jump-coach-agent`. After saving a version, check it loads and the changed sessions are what you meant.
