"""In-memory state built from the read-only fixture files, plus the action log.

All fixture cleanup (case, whitespace, duplicated rows, mixed date formats, mixed
timezones) happens here, once, at load time. Tools and auth only ever see the
normalized structures. The files under ``data/`` are never modified.

The clock is the ``now`` value from ``meta.json``; the codebase never calls
``datetime.now()`` or ``date.today()``.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .faq import FAQSearchEngine

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_LOG_PATH = Path(__file__).resolve().parent.parent / "actions_log.jsonl"

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DMY_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


def parse_iso_to_ist(value: str, tz: ZoneInfo) -> datetime:
    """Parse an ISO-8601 timestamp (``Z`` or offset or naive) into ``tz``."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def parse_progress_date_fixture(value: str) -> date:
    """Parse a progress-log date. Fixtures use both YYYY-MM-DD and DD/MM/YYYY."""
    text = value.strip()
    if _ISO_DATE_RE.match(text):
        return date.fromisoformat(text)
    m = _DMY_DATE_RE.match(text)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return date(year, month, day)
    raise ValueError(f"Unrecognized progress-log date: {value!r}")


def normalize_student_name(raw: str) -> str:
    """Trim, collapse whitespace, and title-case an all-lowercase name."""
    cleaned = " ".join(str(raw).split())
    if cleaned and cleaned == cleaned.lower():
        cleaned = cleaned.title()
    return cleaned


def _norm_id(value: Any) -> str:
    return str(value).strip().upper()


class StateStore:
    """Thread-safe in-memory dataset + mutable action state."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        log_path: Path | str | None = None,
    ) -> None:
        env_data = os.environ.get("ALCOVIA_DATA_DIR")
        env_log = os.environ.get("ALCOVIA_ACTIONS_LOG")
        self.data_dir = Path(data_dir or env_data or DEFAULT_DATA_DIR)
        self.log_path = Path(log_path or env_log or DEFAULT_LOG_PATH)
        self.lock = threading.RLock()
        self._load()

    # ------------------------------------------------------------------ load
    def _load(self) -> None:
        data_dir = self.data_dir

        meta = json.loads((data_dir / "meta.json").read_text(encoding="utf-8"))
        self.tz = ZoneInfo(meta["timezone"])
        self.now = datetime.fromisoformat(meta["now"]).astimezone(self.tz)

        students: dict[str, dict[str, Any]] = {}
        for raw in json.loads((data_dir / "students.json").read_text(encoding="utf-8")):
            sid = _norm_id(raw["student_id"])
            students[sid] = {
                "student_id": sid,
                "name": normalize_student_name(raw["name"]),
                "grade": raw.get("grade"),
                "coach_id": _norm_id(raw["coach_id"]),
                "parent_ids": [_norm_id(p) for p in raw.get("parent_ids", [])],
                "status": raw.get("status"),
                "joined_on": raw.get("joined_on"),
                "phone": raw.get("phone"),
            }
        self.students = students

        parents: dict[str, dict[str, Any]] = {}
        for raw in json.loads((data_dir / "parents.json").read_text(encoding="utf-8")):
            pid = _norm_id(raw["parent_id"])
            parents[pid] = {
                "parent_id": pid,
                "name": raw.get("name"),
                "student_ids": [
                    _norm_id(s) for s in raw.get("student_ids", []) if _norm_id(s) in students
                ],
                "phone": raw.get("phone"),
                "email": raw.get("email"),
            }
        self.parents = parents

        coaches: dict[str, dict[str, Any]] = {}
        for raw in json.loads((data_dir / "coaches.json").read_text(encoding="utf-8")):
            cid = _norm_id(raw["coach_id"])
            coaches[cid] = {
                "coach_id": cid,
                "name": raw.get("name"),
                "email": raw.get("email"),
                "student_ids": [
                    _norm_id(s) for s in raw.get("student_ids", []) if _norm_id(s) in students
                ],
            }
        self.coaches = coaches

        roadmaps: dict[str, dict[str, Any]] = {}
        for raw in json.loads((data_dir / "roadmaps.json").read_text(encoding="utf-8")):
            roadmaps[_norm_id(raw["student_id"])] = raw
        self.roadmaps = roadmaps

        sessions: dict[str, dict[str, Any]] = {}
        for raw in json.loads((data_dir / "sessions.json").read_text(encoding="utf-8")):
            sess_id = _norm_id(raw["session_id"])
            if sess_id in sessions:
                continue  # fixture contains one exact duplicate (S057); keep first
            start_dt = parse_iso_to_ist(raw["start"], self.tz)
            summary = raw.get("summary_for_family")
            if summary is not None:
                summary = summary.strip()
                if not summary:
                    summary = None
            sessions[sess_id] = {
                "session_id": sess_id,
                "student_id": _norm_id(raw["student_id"]),
                "mentor_id": _norm_id(raw.get("mentor_id", "")),
                "mentor_name": raw.get("mentor_name", ""),
                "type": raw.get("type", ""),
                "start_dt": start_dt,
                "start": start_dt.isoformat(),
                "duration_min": int(raw.get("duration_min", 0)),
                "status": raw.get("status", ""),
                "summary_for_family": summary,
                "internal_note": raw.get("internal_note"),
            }
        self.sessions = sessions

        logs: list[dict[str, Any]] = []
        for raw in json.loads((data_dir / "progress_logs.json").read_text(encoding="utf-8")):
            d = parse_progress_date_fixture(raw["date"])
            logs.append(
                {
                    "log_id": raw["log_id"],
                    "student_id": _norm_id(raw["student_id"]),
                    "date_obj": d,
                    "date": d.isoformat(),
                    "text": raw.get("text", ""),
                    "logged_by": raw.get("logged_by"),
                }
            )
        self.progress_logs = logs

        self.raw_faqs = json.loads((data_dir / "faqs.json").read_text(encoding="utf-8"))
        self.faq_engine = FAQSearchEngine(self.raw_faqs)

        # Mutable action state
        self.reschedule_counts: dict[tuple[str, str], int] = {}
        self.task_counter = 0
        self.feedback_counter = 0

    # ---------------------------------------------------------------- reset
    def reset(self) -> None:
        """Reload fixtures, clear counters, truncate the action log."""
        with self.lock:
            self._load()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("w", encoding="utf-8"):
                pass

    # ------------------------------------------------------------ audit log
    def append_action_log(self, entry: dict[str, Any]) -> None:
        """Caller must hold ``self.lock``. Appends one JSON line and flushes."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
