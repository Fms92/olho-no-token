#!/usr/bin/env python3
"""
Local Antigravity transcript analyzer (0 LLM tokens).
Provides fast direct-path discovery and incremental byte-offset parsing
without recursive directory walks (rglob).
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

LOCAL_TZ = datetime.now().astimezone().tzinfo

_USAGE_MARKERS = (
    b'"usage"',
    b'"input_tokens"',
    b'"promptTokenCount"',
    b'"output_tokens"',
    b'"candidatesTokenCount"',
    b'"cache_read_tokens"',
    b'"cache_read_input_tokens"',
    b'"cachedContentTokenCount"',
)
_USER_INPUT_MARKER = b'"USER_INPUT"'
_RE_ANN_TITLE = re.compile(r'title:"((?:[^"\\]|\\.)*)"')
_RE_ANN_VIEW = re.compile(r'last_user_view_time:\{seconds:(\d+)(?:\s+nanos:(\d+))?\}')


def load_antigravity_annotations(
    cache: dict[str, tuple[int, dict[str, Any]]] | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Reads ~/.gemini/antigravity/annotations/*.pbtxt with mtime_ns caching (<1ms warm).
    Antigravity updates last_user_view_time whenever the user clicks/views a conversation,
    allowing instant detection of the currently open conversation even without new messages.
    """
    ann_dir = Path.home() / ".gemini" / "antigravity" / "annotations"
    if not ann_dir.is_dir():
        return {}

    results: dict[str, dict[str, Any]] = {}
    live: set[str] = set()
    try:
        with os.scandir(ann_dir) as it:
            for entry in it:
                if not entry.name.endswith(".pbtxt"):
                    continue
                conv_id = entry.name[:-6]
                live.add(conv_id)
                try:
                    mtime_ns = entry.stat(follow_symlinks=False).st_mtime_ns
                except OSError:
                    continue

                if cache is not None:
                    cached = cache.get(conv_id)
                    if cached and cached[0] == mtime_ns:
                        results[conv_id] = cached[1]
                        continue

                try:
                    raw = Path(entry.path).read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue

                mt = _RE_ANN_TITLE.search(raw)
                mv = _RE_ANN_VIEW.search(raw)
                title = (
                    mt.group(1).replace('\\"', '"').replace("\\\\", "\\").strip()
                    if mt
                    else None
                )
                view_ns = (
                    int(mv.group(1)) * 1_000_000_000 + int(mv.group(2) or 0)
                    if mv
                    else 0
                )
                info = {
                    "title": title or None,
                    "view_ns": view_ns,
                    "mtime_ns": mtime_ns,
                }
                if cache is not None:
                    cache[conv_id] = (mtime_ns, info)
                results[conv_id] = info
    except OSError:
        return {}

    if cache is not None:
        for stale in list(cache.keys()):
            if stale not in live:
                del cache[stale]

    return results


def classify_model(model: str) -> str:
    m = model.lower()
    if any(k in m for k in ("opus", "high", "pro", "ultra")):
        return "pesado"
    if any(k in m for k in ("sonnet", "carbon", "medium", "hydrogen")):
        return "medio"
    return "leve"


def find_transcript_files_with_stat() -> list[tuple[Path, float, int]]:
    """
    Directly probes known transcript locations inside ~/.gemini/antigravity/brain
    using os.scandir (~2ms for 100+ conversations vs ~8s with rglob).
    Returns entries sorted by mtime descending (most recent first).
    """
    root = Path.home() / ".gemini" / "antigravity" / "brain"
    if not root.is_dir():
        return []

    results: list[tuple[Path, float, int]] = []
    try:
        with os.scandir(root) as it:
            for entry in it:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                p_std = os.path.join(entry.path, ".system_generated", "logs", "transcript.jsonl")
                try:
                    st = os.stat(p_std)
                    results.append((Path(p_std), st.st_mtime, st.st_size))
                    continue
                except OSError:
                    pass

                p_legacy = os.path.join(entry.path, "transcript.jsonl")
                try:
                    st = os.stat(p_legacy)
                    results.append((Path(p_legacy), st.st_mtime, st.st_size))
                except OSError:
                    pass
    except OSError:
        return []

    results.sort(key=lambda item: item[1], reverse=True)
    return results


def find_transcript_files() -> list[Path]:
    return [p for p, _, _ in find_transcript_files_with_stat()]


def _parse_ts(raw: Any, fallback_mtime: float) -> datetime:
    if raw:
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(LOCAL_TZ)
        except Exception:
            pass
    return datetime.fromtimestamp(fallback_mtime, tz=LOCAL_TZ)


def _extract_title(content: str, fallback: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.DOTALL)
    text = (m.group(1) if m else content).strip()
    text = " ".join(text.split())
    return (text[:48] + "…") if len(text) > 48 else (text or fallback)


def _has_usage_marker(raw_line: bytes) -> bool:
    for marker in _USAGE_MARKERS:
        if marker in raw_line:
            return True
    return False


def parse_conversation_incremental(
    path: Path,
    prev_state: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """
    Incrementally parses a transcript.jsonl file from the previous byte offset.
    Only lines containing USER_INPUT (until title is found) or usage token markers
    are decoded with json.loads, cutting parse time dramatically.
    """
    full_conv_id = path.parent.parent.parent.name if path.parent.name == "logs" else path.parent.name
    conv_id = full_conv_id[:8]

    try:
        st = path.stat()
        fallback_mtime = st.st_mtime
        file_size = st.st_size
    except OSError:
        return None, {}

    if (
        prev_state
        and isinstance(prev_state.get("events"), list)
        and 0 <= int(prev_state.get("offset", 0)) <= file_size
    ):
        offset = int(prev_state["offset"])
        title = str(prev_state.get("title") or f"Conversa {conv_id}")
        found_title = bool(prev_state.get("found_title", False))
        events: list[dict[str, Any]] = prev_state["events"]
        peak_context = int(prev_state.get("peak_context", 0))
    else:
        offset = 0
        title = f"Conversa {conv_id}"
        found_title = False
        events = []
        peak_context = 0

    new_offset = offset
    try:
        with path.open("rb") as fh:
            if offset > 0:
                fh.seek(offset)
            while True:
                line_start = fh.tell()
                raw_line = fh.readline()
                if not raw_line:
                    break

                # If the last line has no trailing newline, check if it's complete JSON;
                # if it's still being flushed to disk, stop at line_start and retry next cycle.
                ends_nl = raw_line.endswith(b"\n")
                stripped = raw_line.strip()
                if not stripped:
                    new_offset = fh.tell()
                    continue

                want_title = (not found_title) and (_USER_INPUT_MARKER in stripped)
                want_usage = _has_usage_marker(stripped)

                if not want_title and not want_usage:
                    if ends_nl:
                        new_offset = fh.tell()
                    else:
                        new_offset = line_start
                    continue

                try:
                    obj = json.loads(stripped.decode("utf-8", errors="ignore"))
                except Exception:
                    if ends_nl:
                        new_offset = fh.tell()
                    else:
                        new_offset = line_start
                    continue

                new_offset = fh.tell()

                if want_title and obj.get("type") == "USER_INPUT" and obj.get("content"):
                    title = _extract_title(str(obj["content"]), title)
                    found_title = True

                if not want_usage:
                    continue

                usage = obj.get("usage") or (obj.get("message") or {}).get("usage")
                src = usage if isinstance(usage, dict) else obj

                inp = int(src.get("input_tokens") or src.get("promptTokenCount") or 0)
                out = int(src.get("output_tokens") or src.get("candidatesTokenCount") or 0)
                cache_r = int(
                    src.get("cache_read_tokens")
                    or src.get("cache_read_input_tokens")
                    or src.get("cachedContentTokenCount")
                    or 0
                )
                cache_w = int(src.get("cache_creation_input_tokens") or 0)

                if inp + out + cache_r + cache_w == 0:
                    continue

                model = str(
                    obj.get("model")
                    or (obj.get("message") or {}).get("model")
                    or "Antigravity"
                )
                dt = _parse_ts(obj.get("created_at") or obj.get("timestamp"), fallback_mtime)
                tier = classify_model(model)
                total = inp + cache_w + cache_r + out
                ctx = inp + cache_w + cache_r
                if ctx > peak_context:
                    peak_context = ctx
                events.append({
                    "ts": dt,
                    "model": model,
                    "tier": tier,
                    "input": inp + cache_w,
                    "cache": cache_r,
                    "output": out,
                    "total": total,
                    "context": ctx,
                })
    except OSError:
        return None, {}

    next_state = {
        "offset": new_offset,
        "title": title,
        "found_title": found_title,
        "events": events,
        "peak_context": peak_context,
    }

    if not events:
        return None, next_state

    return (
        {
            "id": f"ag:{conv_id}",
            "full_id": full_conv_id,
            "title": title,
            "events": events,
            "peak_context": peak_context,
            "verdict": "adequado",
            "task_complexity": "media",
            "suggestion": None,
        },
        next_state,
    )


def parse_conversation(path: Path) -> dict[str, Any] | None:
    parsed, _ = parse_conversation_incremental(path, None)
    return parsed


def aggregate_window(
    conversations: list[dict[str, Any]],
    now: datetime,
    start: datetime,
) -> dict[str, Any]:
    input_tokens = 0
    output_tokens = 0
    cache_read_tokens = 0
    calls = 0
    active_days = set()
    model_stats: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"calls": 0, "tokens": 0}
    )

    for conv in conversations:
        for ev in conv.get("events", []):
            ts = ev["ts"]
            if ts < start:
                continue
            input_tokens += ev["input"]
            output_tokens += ev["output"]
            cache_read_tokens += ev["cache"]
            calls += 1
            active_days.add(ts.date())
            key = (ev["model"], ev["tier"])
            model_stats[key]["calls"] += 1
            model_stats[key]["tokens"] += ev["total"]

    total_tokens = input_tokens + output_tokens + cache_read_tokens
    cache_hit_pct = round((cache_read_tokens / total_tokens) * 100.0, 1) if total_tokens > 0 else 0.0
    hours = max(1.0, (now - start).total_seconds() / 3600.0)
    pace_tokens_per_hour = round((input_tokens + output_tokens) / hours, 1)
    pace_tokens_per_active_day = round(total_tokens / max(1, len(active_days)), 1)

    by_model = [
        {"model": model, "tier": tier, "calls": st["calls"], "tokens": st["tokens"]}
        for (model, tier), st in sorted(model_stats.items(), key=lambda x: -x[1]["tokens"])
    ]

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "total_tokens": total_tokens,
        "cache_hit_pct": cache_hit_pct,
        "calls": calls,
        "pace_tokens_per_hour": pace_tokens_per_hour,
        "pace_tokens_per_active_day": pace_tokens_per_active_day,
        "by_model": by_model,
        "model_mismatches": [],
    }
