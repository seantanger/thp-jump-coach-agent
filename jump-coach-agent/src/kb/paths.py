"""Locations of the data, all under $THP_DATA_DIR (default: the data/ folder of this clone)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv


def data_dir() -> Path:
    load_dotenv()
    return Path(os.getenv("THP_DATA_DIR") or Path(__file__).parents[3] / "data").expanduser().resolve()


def chunks_dir() -> Path:
    return data_dir() / "chunks"


def index_dir() -> Path:
    return data_dir() / "index"


def eval_dir() -> Path:
    return data_dir() / "eval"


def templates_dir() -> Path:
    return data_dir() / "templates"


def athlete_dir() -> Path:
    """Profile, training log, program versions and Planner checkpoints."""
    return data_dir() / "athlete"


def read_jsonl(path: Path) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f]


def load_chunks(method: str) -> list[dict]:
    path = chunks_dir() / f"{method}.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"no transcript library at {path}: build it first (README, \"Build the library\")")
    return read_jsonl(path)


def traces_dir() -> Path:
    return data_dir() / "traces"
