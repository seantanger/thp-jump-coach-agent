# Jump Coach Agent

A vertical jump coach that runs on your own machine. It answers questions from John Evans and THP Strength
YouTube transcripts, with a timestamped link behind every claim. It knows your numbers, your plan and your training
log. It writes training plans and changes them when life gets in the way, and saves nothing until you approve it.

Everything is local: your profile, log, plans, chats and the transcript library are files in `data/`. Only the calls
to the language model you choose leave your machine, and with a local Ollama model not even those.

Not affiliated with John Evans or THP Strength. This is not medical advice: see a physio about pain that is sharp,
getting worse or not going away.

## What it does

- **Answers questions** ("why would eccentric strength help my vertical?") with cited sources.
- **Finds your deficit**: THP's thresholds applied in code to your lifts, jumps and RSI, each threshold cited.
- **Writes a plan**: researches the library for your deficit, schedule and equipment, then writes the phases and the
  first phase's weeks. Later it writes the next weeks from your plan and your log.
- **Changes it**: a *reschedule* only moves sessions (gym closed, travel); a *change* rewrites days (knee pain, a swap).
- **Keeps your log**: tell it what you did and how it felt, and it writes that down.

## Setup

You need [uv](https://docs.astral.sh/uv/) and one of:
an [Anthropic API key](https://platform.claude.com/), [Ollama](https://ollama.com) for a local model, or Claude
Desktop (see below; no API key needed).

```bash
git clone https://github.com/seantanger/thp-jump-coach-agent.git
cd thp-jump-coach-agent
uv sync --all-packages --all-groups
cp jump-coach-agent/.env.example jump-coach-agent/.env    # then put your key in it
```

### Build the library

The transcripts are not in this repo; you download them from YouTube to your own machine.

```bash
uv run scripts/list_videos.py                 # list both channels' videos
uv run scripts/collect.py --tab videos        # download captions: hours; stops if YouTube limits you, rerun to go on
uv run scripts/clean.py                       # fix transcription errors
cd jump-coach-agent
uv run python -m scripts.build_chunks         # cut them into one-minute passages (about a minute)
```

Try it on a few videos first with `uv run scripts/collect.py --channel JohnEvans --tab videos --limit 20`. If YouTube
answers "too many requests" (HTTP 429), wait a day before going on.

That is enough for keyword search (`RETRIEVAL_MODE=bm25`, the default in `.env.example`). Search by meaning finds the
right passage more often. It needs Ollama and an index, about 2 hours on a CPU for the full library:

```bash
ollama pull nomic-embed-text
uv run python -m scripts.build_index charsplit_matched    # resumable: rerun after a stop
# then set RETRIEVAL_MODE=dense in .env
```

## Use it

From `jump-coach-agent/`:

```bash
uv run streamlit run ui/app.py       # then open http://127.0.0.1:8501
```

- **Chat**: ask, report a workout, or ask for a plan or a change. Drafts appear under the answer with Approve, Reject
  and Ask for changes. Past chats are in the sidebar.
- **Plan**: your profile form, the plan week by week, New plan and Next weeks.
- **Log**: what you did, by day.

Start with your profile (the form on the Plan tab, or just tell the coach), then ask for a plan. A new plan takes
minutes. "Developer view" in the sidebar shows full source links, citation checks, searches and tokens.

The same from the terminal:

```bash
uv run python -m scripts.plan profile
uv run python -m scripts.plan new
uv run python -m scripts.plan next
uv run python -m scripts.plan reschedule "gym closed on Friday"
uv run python -m scripts.plan change "knee at 3/10 after jumping"
uv run python -m scripts.plan show
uv run python -m scripts.ask "Why would eccentric strength help my vertical?"    # one question, no athlete data
```

### In Claude Desktop

`mcp_server/server.py` gives Claude Desktop the library, your data and the same plan checks. Claude writes the plans
itself, so this needs no API key. Add to `claude_desktop_config.json`, with your own path:

```json
{"mcpServers": {"jump-coach": {
  "command": "uv",
  "args": ["--directory", "/path/to/thp-jump-coach-agent/jump-coach-agent", "run", "python", "-m", "mcp_server.server"]
}}}
```

Leave `approve_draft` on "ask every time": it is the tool that saves a plan.

### Models

`DEFAULT_MODEL` in `.env`, written `<provider>:<model>`; `COACH_MODEL` and `PLANNER_MODEL` override it per role.

```bash
DEFAULT_MODEL=anthropic:claude-sonnet-5-6
DEFAULT_MODEL=ollama:qwen3:4b            # fully local
```

Any model must support tool calling. Small local models can answer questions, but writing a plan needs a long context
and careful structured output, so expect them to fail the plan checks often.

## How it works

| Part | What it does |
|---|---|
| **Coach** (`src/coach/`, `prompts/coach.v7.md`) | One LangGraph agent. The saved plan is in its instructions on every call; the library, profile, log and deficit are tools |
| **Planner** (`src/planner/`) | A second graph the coach calls: research, write, check, pause for you, save. For an edit it changes only the days asked for; a reschedule returns references to sessions, so it can't alter one |
| **Deficit** (`src/deficit.py`) | Plain code, no model |
| **Checks** (`src/planner/plan_checks.py`, `src/coach/citations.py`) | A plan may cite only passages it was shown or that the saved plan cites; phases and weeks must line up; training days must fit your schedule. A failed draft goes back to the writer at most twice |
| **Approval** | The planner pauses with a LangGraph `interrupt`; only your approval saves a new version, and old versions are never overwritten |

The checks prove where a citation comes from and that the calendar fits. They don't prove that a passage supports the
claim, or that hard days, jumping volume or equipment are right for you: read a draft before you approve it.

Files, all under `data/`:

| Path | What |
|---|---|
| `athlete/profile.json`, `athlete/log.jsonl`, `athlete/program/vNNNN.json` | your profile, log and plan versions (not committed) |
| `athlete/checkpoints.sqlite`, `athlete/chats.jsonl` | chats and drafts waiting for you (not committed) |
| `raw/`, `clean/`, `chunks/`, `index/`, `traces/` | transcripts, search data and run traces (not committed) |

`AGENTS.md` holds the rules every prompt starts with. Only `src/llm.py` knows about model providers.

```bash
uv run pytest      # from jump-coach-agent; no network, no model calls, never your data
```

This began as a course project (WatSPEED Agentic AI, University of Waterloo): the submission is
`notebooks/final_submission.ipynb`, at commit `b05b867`. The notebooks describe that version and don't run on this one.

## License

[MIT](LICENSE) for the code. Quotes from the videos (in `data/eval/`) belong to their creators.

## Reference

Commands are run from `jump-coach-agent/`.

### Comparing models

```bash
uv run python -m scripts.compare_models                         # models in COMPARE_MODELS
uv run python -m scripts.compare_models ollama:qwen3:4b         # or list specs explicitly
```

For each model it reports tool-call success (`jump_height` called with every
needed flight time, no wrong arguments, no tool errors; repeated correct calls are
counted separately as redundant calls), correct result (the final answer states the right cm
value, within 0.2 cm), and seconds per prompt. A warm-up call is excluded from
the timing. Full answers are written to `results/compare_models.json`.

### Chunking the transcripts

```bash
uv run python -m scripts.build_chunks      # ~1 min, offline, deterministic
uv run python -m scripts.time_embeddings   # optional: needs Ollama, ~1 min
```

Only long videos are chunked (`is_short == False`, `has_speech` and
`coaching_content` true); every skipped file and its reason is listed in the
report. Output, all in `$THP_DATA_DIR/chunks/`:

| File | Method |
|---|---|
| `timewindow.jsonl` | **Main.** Windows of whole caption segments: ~60 s target, 30 s min, 90 s max (a longer chunk is always a single segment). Within the 30-90 s range it cuts at the largest pause; pauses within 0.25 s of the largest count as ties, and the one closest to 60 s wins. The segments that start in the last ~10 s (at least the last segment) are repeated at the start of the next chunk. Empty segments are dropped. Settings: `TIMEWINDOW_CONFIG` in `src/kb/chunk.py`. |
| `charsplit_350.jsonl` | Course baseline (mod-5-seed): segments joined with spaces, `RecursiveCharacterTextSplitter(chunk_size=350, chunk_overlap=50)`. |
| `charsplit_matched.jsonl` | Same splitter, `chunk_size=937, chunk_overlap=134`: sized so its median chunk length matched timewindow's on the 2026-10 corpus (course's 50/350 overlap ratio). Fixed so new videos don't change existing chunk IDs, which saved plans cite. |
| `report.md` | Per-method counts and distributions, mid-segment cuts, promo flags, skipped videos, 15 seeded sample chunks with links, embedding timing. |

Pauses are *estimated*: almost all the captions are YouTube auto-captions in
"rolling" layout, where a segment's `end` is the next-but-one segment's
`start`, so `start - previous end` is nearly always negative. The chunker
instead subtracts each segment's expected speaking time (words x the video's
median seconds per word) from the gap to the next segment's start.

Every method writes the same record fields: `chunk_id`, `method`, video
metadata, `start`/`end` (from whole segments; for charsplit, the segments holding
the chunk's first and last character), `url_t` (YouTube link at `start`),
`timestamp` (`mm:ss` / `h:mm:ss`), `text`, `word_count`, `n_segments`,
`n_uncertain` (uncertain cleaning changes inside the chunk), `promo_candidate` +
`promo_hits` (ids from `config/promo_patterns.yaml`; flagged, never dropped),
empty `tags`, and `chunker_version` (code version + settings hash).
`chunk_id` is `<video_id>@<int(start)>` for timewindow and
`<video_id>@<int(start)>#<n>` for charsplit (`@` because video IDs contain `-`
and `_`).

### Retrieval index

```bash
# ~6 h on CPU for all three methods (timewindow first). Survives the session,
# keeps the Mac awake, and is resumable: rerun the same command after any stop.
mkdir -p ../data/index
nohup caffeinate -i uv run python -u -m scripts.build_index >> ../data/index/build.log 2>&1 &
tail -f ../data/index/build.log     # progress + ETA every 10 batches
```

- One persistent Chroma collection per method in `$THP_DATA_DIR/index/<method>/`
  (cosine). Each chunk is embedded with `get_embeddings()` as
  `search_document: title: <title>\n<text>`; queries get `search_query: `
  (nomic-embed-text's task prefixes, from `embedding_prefixes()` in `src/llm.py`).
- Metadata = every chunk field except `text` / `tags` (`promo_hits` joined with
  commas) plus `text_sha1`. Rerunning skips chunks already embedded with the same
  text, re-embeds changed ones, and deletes IDs no longer in the chunk file. A
  collection built with one embedding model refuses to be reused with another.
- Chunks under 15 words are not indexed (`INDEX_CONFIG["min_words"]`, or
  `--min-words`). Skipped: timewindow 86, charsplit_matched 0, charsplit_350 82.
- `promo_candidate` chunks stay in the index (they mostly contain real coaching);
  `search(..., exclude_promo=True)` filters them out.
- `search(..., prefer_recent=w)` re-ranks the top 50 toward newer uploads (RRF of
  the relevance ranking and a newest-first ranking, weight `w` on the date side).
  Off by default: at `w=1` recall@5 drops ~0.2; at `w=0.2` it is roughly neutral.
- `search(..., since="2026")` keeps only videos uploaded on/after that date (ISO
  prefix; works in every mode). 2026-only costs ~0.1 recall@5 (3 of 30 questions
  have no 2026 source); since 2024 costs nothing measurable.
- BM25 (`rank_bm25` Okapi, lowercase alphanumeric tokens, over the same filtered
  chunks and the same title + text) is rebuilt at load in a few seconds.
- Hybrid = reciprocal rank fusion (k=60) of the dense and BM25 top-50.
- Don't query a method's collection while `build_index` is still writing to it:
  Chroma's on-disk store isn't safe for a second process mid-write (filtered
  queries can fail with "Error finding id"). Each method has its own directory,
  so a finished method can be searched while the next one builds.

```python
from src.kb.search import search
search("my knee hurts after dunking", k=5, method="timewindow", mode="hybrid")
```

### Retrieval eval

```bash
uv run python -m scripts.eval_retrieval --review   # also (re)writes questions_review.md
uv run python -m scripts.eval_retrieval --prefer-recent 0.2   # also score recency re-ranking
uv run python -m scripts.eval_retrieval --since 2026          # also score a 2026-only search
```

- Questions: `$THP_DATA_DIR/eval/questions.yaml` (private: gold quotes are
  transcript text). 30 in-scope questions across nine topics plus 5
  out-of-scope ones (`gold: []`, excluded from recall, kept for refusal tests).
  Gold is a list of `{video_id, start, end, quote}` **time ranges**, not chunk IDs,
  so every chunking method is scored the same way.
- Hit = a retrieved chunk from a gold video whose `[start, end]` overlaps a gold
  range. Reported per method x mode: recall@1/5/10 (share of questions with at
  least one hit), MRR, video@5 (a gold video in the top 5; a diagnostic for
  incomplete gold), and % of top-5 results that are `promo_candidate`.
- Results are labelled *preliminary* while any question is `status: unverified`.
  Check them with `questions_review.md` (YouTube links at each gold range).
- Dense / hybrid are skipped for methods whose index is still building.
- After editing gold, `uv run python -m scripts.rescore_eval [--review]` re-marks
  the saved top-10 per question and recomputes every metric without searching
  (no Ollama). Gold added outside the saved top 10 can't change recall@10;
  rerun `eval_retrieval` for that.

### QA eval

```bash
uv run python -m scripts.run_qa
```

Asks the coach every question in `data/eval/questions.yaml` and scores its citations against the gold time ranges.
Results: `results/qa_eval.{json,md}`; full answers in `data/eval/qa_answers_<UTC timestamp>.md`.
