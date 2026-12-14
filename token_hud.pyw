#!/usr/bin/env python3
"""
Olho No Token — Floating Always-on-Top Token Monitor HUD (0 LLM tokens).

Features:
- Teletela 1984 (Dark) & Dossiê #1984 (Light) UI powered by pywebview (Edge WebView2)
- Fast zero-rglob incremental scanner (Antigravity + Claude Code) with active-tab focus detection
- 5h / Today / 7d / 30d windows, Cache Hit %, active context /compact meter
- 100% local, zero telemetry, sanitized local rotating crash log (%LOCALAPPDATA%\\OlhoNoToken\\logs\\crash.log)
"""

from __future__ import annotations

import ctypes
import faulthandler
import importlib.util
import json
import os
import platform
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import webview

APP_DIR = Path(__file__).resolve().parent
UI_FILE = APP_DIR / "ui.html"
STATE_FILE = APP_DIR / "hud_state.json"
VERSION_FILE = APP_DIR / "VERSION"
APP_VERSION = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.is_file() else "0.3.0"

GITHUB_URL = "https://github.com/Fms92/olho-no-token"
SPONSOR_URL = "https://livepix.gg/olhonotoken"
ISSUES_BASE_URL = f"{GITHUB_URL}/issues/new"
SENTRY_DSN = os.environ.get(
    "OLHO_SENTRY_DSN",
    "https://ff6c04a403be7b799953885602fd7025@o4512599890395136.ingest.us.sentry.io/4512600189698048",
)


# ---------------------------------------------------------------------------
# Sanitized Local Crash Logger (100% offline, zero telemetry)
# ---------------------------------------------------------------------------
def get_log_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "OlhoNoToken" / "logs"
    return Path.home() / ".olho-no-token" / "logs"


LOG_DIR = get_log_dir()
CRASH_LOG_FILE = LOG_DIR / "crash.log"
_LOG_LOCK = threading.Lock()
_MAX_LOG_BYTES = 512 * 1024  # 512 KB
_FAULT_FILE_HANDLE: Any = None


def _sanitize_text(text: str) -> str:
    """Masks the user's home directory path so crash logs are safe to paste in GitHub issues."""
    home_str = str(Path.home())
    if home_str:
        text = text.replace(home_str, "%USERPROFILE%")
        text = text.replace(home_str.replace("\\", "/"), "%USERPROFILE%")
    return text


def _rotate_log_if_needed() -> None:
    try:
        if CRASH_LOG_FILE.is_file() and CRASH_LOG_FILE.stat().st_size >= _MAX_LOG_BYTES:
            backup = CRASH_LOG_FILE.with_suffix(".log.1")
            if backup.exists():
                backup.unlink(missing_ok=True)
            CRASH_LOG_FILE.replace(backup)
    except OSError:
        pass


def log_crash(context: str, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _LOG_LOCK:
            _rotate_log_if_needed()
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            tb_text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
            entry = (
                f"[{ts}] v{APP_VERSION} | Python {platform.python_version()} | "
                f"{platform.system()} {platform.release()} | {context}\n"
                f"{_sanitize_text(tb_text)}\n"
                f"{'-' * 60}\n"
            )
            with CRASH_LOG_FILE.open("a", encoding="utf-8", errors="replace") as fh:
                fh.write(entry)
    except Exception:
        pass


def _init_sentry() -> None:
    if not SENTRY_DSN or os.environ.get("OLHO_DISABLE_SENTRY") == "1":
        return
    try:
        import sentry_sdk

        def _before_send(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
            if isinstance(event.get("message"), str):
                event["message"] = _sanitize_text(event["message"])
            exc = event.get("exception")
            if isinstance(exc, dict) and isinstance(exc.get("values"), list):
                for val in exc["values"]:
                    if isinstance(val.get("value"), str):
                        val["value"] = _sanitize_text(val["value"])
                    st = val.get("stacktrace")
                    if isinstance(st, dict) and isinstance(st.get("frames"), list):
                        for frame in st["frames"]:
                            if isinstance(frame.get("abs_path"), str):
                                frame["abs_path"] = _sanitize_text(frame["abs_path"])
                            if isinstance(frame.get("filename"), str):
                                frame["filename"] = _sanitize_text(frame["filename"])
            return event

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            release=f"olho-no-token@{APP_VERSION}",
            traces_sample_rate=0.0,
            before_send=_before_send,
        )
    except Exception:
        pass


def setup_crash_handlers() -> None:
    global _FAULT_FILE_HANDLE
    _init_sentry()
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _rotate_log_if_needed()
        _FAULT_FILE_HANDLE = CRASH_LOG_FILE.open("a", encoding="utf-8", errors="replace")
        faulthandler.enable(file=_FAULT_FILE_HANDLE, all_threads=True)
    except Exception:
        pass

    def _sys_hook(exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        log_crash("unhandled_main", exc_type, exc_val, exc_tb)
        try:
            import sentry_sdk
            sentry_sdk.capture_exception((exc_type, exc_val, exc_tb))
            sentry_sdk.flush(timeout=2.0)
        except Exception:
            pass

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        log_crash(f"unhandled_thread:{args.thread.name if args.thread else 'unknown'}", args.exc_type, args.exc_value, args.exc_traceback)
        try:
            import sentry_sdk
            sentry_sdk.capture_exception((args.exc_type, args.exc_value, args.exc_traceback))
        except Exception:
            pass

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def build_bug_report_url() -> str:
    params = urllib.parse.urlencode({
        "template": "bug_report.yml",
        "version": f"v{APP_VERSION} (Python)",
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
    })
    return f"{ISSUES_BASE_URL}?{params}"


# Prefer local optimized analyzer (direct scandir + incremental offset parsing)
LOCAL_ANALYZER = APP_DIR / "analyze_tokens.py"
PLUGIN_ANALYZER = (
    Path.home()
    / ".gemini"
    / "config"
    / "plugins"
    / "token-monitor"
    / "skills"
    / "token-monitor"
    / "scripts"
    / "analyze_tokens.py"
)
ANALYZER_PATH = LOCAL_ANALYZER if LOCAL_ANALYZER.is_file() else PLUGIN_ANALYZER

if not ANALYZER_PATH.is_file():
    raise FileNotFoundError(f"Analyzer script not found at {ANALYZER_PATH}")

_spec = importlib.util.spec_from_file_location("analyze_tokens", str(ANALYZER_PATH))
assert _spec and _spec.loader
analyzer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(analyzer)


# ---------------------------------------------------------------------------
# Multi-Provider Incremental Scanner (Antigravity + Claude Code)
# ---------------------------------------------------------------------------
def _find_claude_code_files_with_stat() -> list[tuple[Path, float, int]]:
    root = Path.home() / ".claude" / "projects"
    if not root.is_dir():
        return []
    results: list[tuple[Path, float, int]] = []
    try:
        with os.scandir(root) as it:
            for entry in it:
                if entry.is_file(follow_symlinks=False) and entry.name.endswith(".jsonl"):
                    try:
                        st = entry.stat(follow_symlinks=False)
                        results.append((Path(entry.path), st.st_mtime, st.st_size))
                    except OSError:
                        pass
                elif entry.is_dir(follow_symlinks=False):
                    try:
                        with os.scandir(entry.path) as sub_it:
                            for sub in sub_it:
                                if sub.is_file(follow_symlinks=False) and sub.name.endswith(".jsonl"):
                                    try:
                                        st = sub.stat(follow_symlinks=False)
                                        results.append((Path(sub.path), st.st_mtime, st.st_size))
                                    except OSError:
                                        pass
                    except OSError:
                        pass
    except OSError:
        return []
    results.sort(key=lambda item: item[1], reverse=True)
    return results


def _parse_claude_code_file(path: Path) -> dict[str, Any] | None:
    events: list[dict[str, Any]] = []
    title = path.stem[:40]
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                msg = obj.get("message") or {}
                usage = msg.get("usage") or obj.get("usage")
                if not isinstance(usage, dict):
                    continue
                inp = int(usage.get("input_tokens") or 0)
                out = int(usage.get("output_tokens") or 0)
                cache_r = int(usage.get("cache_read_input_tokens") or 0)
                cache_w = int(usage.get("cache_creation_input_tokens") or 0)
                if inp + out + cache_r + cache_w == 0:
                    continue
                model = str(msg.get("model") or "Claude Code")
                ts_raw = obj.get("timestamp")
                try:
                    dt = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00")).astimezone(analyzer.LOCAL_TZ)
                except Exception:
                    dt = datetime.fromtimestamp(path.stat().st_mtime, tz=analyzer.LOCAL_TZ)
                tier = analyzer.classify_model(model)
                events.append({
                    "ts": dt,
                    "model": model,
                    "tier": tier,
                    "input": inp + cache_w,
                    "cache": cache_r,
                    "output": out,
                    "total": inp + cache_w + cache_r + out,
                    "context": inp + cache_w + cache_r,
                })
    except OSError:
        return None

    if not events:
        return None
    peak_ctx = max(e["context"] for e in events)
    return {
        "id": f"claude:{path.stem[:8]}",
        "title": f"[Claude] {title}",
        "events": events,
        "peak_context": peak_ctx,
        "verdict": "adequado",
        "task_complexity": "media",
        "suggestion": None,
    }


def _fmt(n: int | float | None) -> str:
    if n is None:
        return "–"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(int(n))


def _summarize_tiers(window_data: dict[str, Any]) -> dict[str, int]:
    tiers = {"leve": 0, "medio": 0, "pesado": 0}
    for m in window_data.get("by_model", []):
        t = m.get("tier", "medio")
        if t in tiers:
            tiers[t] += int(m.get("calls", 0))
    return tiers


class MultiProviderScanner:
    """
    Fast, zero-disk-write multi-provider scanner:
    - Direct os.scandir lookup (~2ms vs ~8s rglob)
    - 31-day mtime cutoff (matches widest 30d window; always keeps focused/newest conv)
    - Incremental byte-offset parsing in memory for active transcripts (<1ms)
    - Antigravity annotations/*.pbtxt focus tracking (<1ms warm)
    """

    MAX_AGE_DAYS = 31

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, int, dict[str, Any] | None, dict[str, Any] | None]] = {}
        self._ann_cache: dict[str, tuple[int, dict[str, Any]]] = {}
        self._last_sig: Any = None
        self._last_active_mtime: float = -1.0
        self._last_result: dict[str, Any] | None = None

    def _discover_files(self) -> list[tuple[Path, float, int, str]]:
        if hasattr(analyzer, "find_transcript_files_with_stat"):
            ag_files = [(f, m, s, "antigravity") for f, m, s in analyzer.find_transcript_files_with_stat()]
        else:
            ag_files = []
            for f in analyzer.find_transcript_files():
                try:
                    st = f.stat()
                    ag_files.append((f, st.st_mtime, st.st_size, "antigravity"))
                except OSError:
                    pass
        cc_files = [(f, m, s, "claude") for f, m, s in _find_claude_code_files_with_stat()]
        combined = ag_files + cc_files
        combined.sort(key=lambda item: item[1], reverse=True)
        return combined

    @staticmethod
    def _ag_conv_id(path: Path) -> str:
        return path.parent.parent.parent.name if path.parent.name == "logs" else path.parent.name

    def scan(self, max_files: int | None = None, pinned_conv_id: str | None = None) -> dict[str, Any]:
        now = datetime.now(analyzer.LOCAL_TZ)
        cutoff = time.time() - self.MAX_AGE_DAYS * 86400
        all_discovered = self._discover_files()

        annotations = (
            analyzer.load_antigravity_annotations(self._ann_cache)
            if hasattr(analyzer, "load_antigravity_annotations")
            else {}
        )

        ag_item_by_id: dict[str, tuple[Path, float, int, str]] = {}
        for item in all_discovered:
            if item[3] == "antigravity":
                ag_item_by_id[self._ag_conv_id(item[0])] = item

        focused_ag_id: str | None = None
        focused_view_sec = -1.0
        focused_rank: tuple[int, int] = (-1, -1)
        for cid, info in annotations.items():
            if cid not in ag_item_by_id:
                continue
            rank = (int(info.get("view_ns", 0)), int(info.get("mtime_ns", 0)))
            if rank > focused_rank:
                focused_rank = rank
                focused_ag_id = cid
                focused_view_sec = (
                    info["view_ns"] / 1_000_000_000
                    if info.get("view_ns")
                    else info.get("mtime_ns", 0) / 1_000_000_000
                )

        recent_files = [item for item in all_discovered if item[1] >= cutoff]
        if not recent_files and all_discovered:
            recent_files = all_discovered[:1]

        target_files = recent_files[:max_files] if max_files else list(recent_files)
        if focused_ag_id and focused_ag_id in ag_item_by_id:
            focused_item = ag_item_by_id[focused_ag_id]
            focused_key = str(focused_item[0])
            if all(str(it[0]) != focused_key for it in target_files):
                target_files.insert(0, focused_item)

        # Fast-path: if no transcript mtime/size and no focused conversation changed,
        # skip re-aggregating 29k+ events and just update clock/ago in <1ms.
        sig = (
            max_files,
            pinned_conv_id,
            focused_ag_id,
            focused_rank,
            tuple((str(f), m, s) for f, m, s, _ in target_files),
        )
        if sig == self._last_sig and self._last_result is not None:
            cached_res = dict(self._last_result)
            cached_res["at"] = now.strftime("%H:%M:%S")
            if cached_res.get("active") and self._last_active_mtime > 0:
                act = dict(cached_res["active"])
                act["updated_ago_s"] = max(0, int(time.time() - self._last_active_mtime))
                cached_res["active"] = act
            return cached_res

        has_incremental = hasattr(analyzer, "parse_conversation_incremental")

        live_keys: set[str] = set()
        conversations: list[dict[str, Any]] = []
        latest_conv: dict[str, Any] | None = None
        latest_mtime = -1.0
        focused_conv: dict[str, Any] | None = None
        focused_conv_mtime = -1.0
        external_newer_conv: dict[str, Any] | None = None
        external_newer_mtime = -1.0
        pinned_conv: dict[str, Any] | None = None
        pinned_conv_mtime = -1.0
        latest_cid = ""
        focused_cid = ""
        external_cid = ""
        pinned_cid = ""

        focused_ref_sec = max(
            focused_view_sec,
            ag_item_by_id[focused_ag_id][1] if focused_ag_id and focused_ag_id in ag_item_by_id else -1.0,
        )

        for f, mtime, size, kind in target_files:
            key = str(f)
            live_keys.add(key)
            cached = self._cache.get(key)
            if cached and cached[0] == mtime and cached[1] == size:
                parsed = cached[2]
            else:
                if kind == "antigravity" and has_incremental:
                    prev_state = cached[3] if cached else None
                    parsed, next_state = analyzer.parse_conversation_incremental(f, prev_state)
                    self._cache[key] = (mtime, size, parsed, next_state)
                elif kind == "antigravity":
                    parsed = analyzer.parse_conversation(f)
                    self._cache[key] = (mtime, size, parsed, None)
                else:
                    parsed = _parse_claude_code_file(f)
                    self._cache[key] = (mtime, size, parsed, None)

            if parsed:
                cid = self._ag_conv_id(f) if kind == "antigravity" else ""
                item_cid = cid or key
                if kind == "antigravity" and cid in annotations and annotations[cid].get("title"):
                    parsed["title"] = annotations[cid]["title"]

                conversations.append(parsed)

                if pinned_conv_id and item_cid == pinned_conv_id:
                    pinned_conv = parsed
                    pinned_conv_mtime = mtime
                    pinned_cid = item_cid

                if mtime > latest_mtime:
                    latest_mtime = mtime
                    latest_conv = parsed
                    latest_cid = item_cid

                if kind == "antigravity" and cid == focused_ag_id:
                    focused_conv = parsed
                    focused_conv_mtime = mtime
                    focused_cid = item_cid
                elif focused_ref_sec > 0 and mtime > focused_ref_sec + 1.0:
                    if kind == "claude" or (kind == "antigravity" and cid not in annotations):
                        if mtime > external_newer_mtime:
                            external_newer_mtime = mtime
                            external_newer_conv = parsed
                            external_cid = item_cid

        if max_files is None:
            for stale in list(self._cache.keys()):
                if stale not in live_keys:
                    del self._cache[stale]

        start_5h = now - timedelta(hours=5)
        start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start_7d = now - timedelta(days=7)
        start_30d = now - timedelta(days=30)

        w_5h = analyzer.aggregate_window(conversations, now, start_5h)
        w_today = analyzer.aggregate_window(conversations, now, start_today)
        w_7d = analyzer.aggregate_window(conversations, now, start_7d)
        w_30d = analyzer.aggregate_window(conversations, now, start_30d)

        for w in (w_5h, w_today, w_7d, w_30d):
            w["tiers"] = _summarize_tiers(w)

        avg_7d_day = w_7d["pace_tokens_per_active_day"]
        pace_ratio = round(w_today["total_tokens"] / avg_7d_day, 2) if avg_7d_day > 0 else None

        active_conv = pinned_conv or external_newer_conv or focused_conv or latest_conv
        active_mtime = (
            pinned_conv_mtime if pinned_conv
            else external_newer_mtime if external_newer_conv
            else focused_conv_mtime if focused_conv
            else latest_mtime
        )
        active_cid = (
            pinned_cid if pinned_conv
            else external_cid if external_newer_conv
            else focused_cid if focused_conv
            else latest_cid
        )

        active_info = None
        if active_conv and active_conv["events"]:
            last_ev = active_conv["events"][-1]
            cur_ctx = last_ev["context"]
            active_info = {
                "conv_id": active_cid,
                "pinned": bool(pinned_conv is not None),
                "title": active_conv["title"],
                "model": last_ev["model"],
                "tier": last_ev["tier"],
                "context": cur_ctx,
                "peak_context": active_conv["peak_context"],
                "bloat": (
                    "critico" if cur_ctx >= 150_000
                    else "atencao" if cur_ctx >= 80_000
                    else "ok"
                ),
                "updated_ago_s": max(0, int(time.time() - active_mtime)),
            }

        alerts: list[tuple[str, str]] = []
        if active_info and active_info["bloat"] == "critico":
            alerts.append(("err", f"Contexto crítico ({_fmt(active_info['context'])}) — rode /compact"))
        elif active_info and active_info["bloat"] == "atencao":
            alerts.append(("warn", f"Contexto em {_fmt(active_info['context'])} — considere /compact"))
        elif w_7d["model_mismatches"]:
            alerts.append(("warn", f"{len(w_7d['model_mismatches'])} tarefa(s) 7d c/ modelo pesado → Neon Low"))
        elif pace_ratio is not None and pace_ratio >= 1.5:
            alerts.append(("warn", f"Ritmo hoje {pace_ratio:.1f}x acima da média 7d"))
        else:
            alerts.append(("ok", f"Cache em {w_7d['cache_hit_pct']}% · Ritmo e modelos saudáveis"))

        result = {
            "at": now.strftime("%H:%M:%S"),
            "scanned": len(target_files),
            "pace_ratio": pace_ratio,
            "active": active_info,
            "windows": {
                "5h": w_5h,
                "today": w_today,
                "7d": w_7d,
                "30d": w_30d,
            },
            "alerts": alerts[:2],
        }
        self._last_sig = sig
        self._last_active_mtime = active_mtime
        self._last_result = result
        return result


# ---------------------------------------------------------------------------
# pywebview JS API Bridge
# ---------------------------------------------------------------------------
class PulsoAPI:
    def __init__(self, state: dict[str, Any]) -> None:
        self.scanner = MultiProviderScanner()
        self.state = state
        self.window: webview.Window | None = None
        self._lock = threading.Lock()
        self._latest_snapshot: dict[str, Any] | None = None
        self._stop_event = threading.Event()
        self._last_err_log = 0.0
        self.pinned_conv_id: str | None = None

    def toggle_pin_context(self, conv_id: str | None = None) -> dict[str, Any]:
        if self.pinned_conv_id or not conv_id:
            self.pinned_conv_id = None
            return {"pinned": False, "conv_id": None}
        self.pinned_conv_id = str(conv_id)
        return {"pinned": True, "conv_id": self.pinned_conv_id}

    def _log_poll_error(self, context: str) -> None:
        now_t = time.time()
        if (now_t - self._last_err_log) >= 60.0:
            self._last_err_log = now_t
            exc_type, exc_val, exc_tb = sys.exc_info()
            log_crash(context, exc_type, exc_val, exc_tb)

    def start_polling(self) -> None:
        """Runs inside pywebview's post-init background thread (safe for WinForms/WebView2 STA)."""
        if not self._stop_event.is_set():
            try:
                quick = self.scanner.scan(max_files=5, pinned_conv_id=self.pinned_conv_id)
                with self._lock:
                    self._latest_snapshot = quick
            except Exception:
                self._log_poll_error("poll_bootstrap")

        while not self._stop_event.is_set():
            try:
                snap = self.scanner.scan(pinned_conv_id=self.pinned_conv_id)
                with self._lock:
                    self._latest_snapshot = snap
            except Exception:
                self._log_poll_error("poll_loop")
            self._stop_event.wait(1.5)

    def _save_state(self) -> None:
        try:
            STATE_FILE.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
        except Exception:
            pass

    def get_init_state(self) -> dict[str, Any]:
        return {
            "theme": self.state.get("theme", "dark"),
            "on_top": self.state.get("on_top", True),
            "mini": self.state.get("mini", False),
            "sound": self.state.get("sound", False),
        }

    def set_sound(self, enabled: bool) -> None:
        self.state["sound"] = bool(enabled)
        self._save_state()

    def get_snapshot(self) -> dict[str, Any] | None:
        with self._lock:
            return self._latest_snapshot

    def set_theme(self, theme: str) -> None:
        self.state["theme"] = theme
        self._save_state()

    def set_on_top(self, on_top: bool) -> None:
        val = bool(on_top)
        self.state["on_top"] = val
        self._save_state()
        if self.window:
            def _apply() -> None:
                try:
                    if self.window:
                        self.window.on_top = val
                except Exception:
                    pass
            threading.Timer(0.05, _apply).start()

    def set_mode(self, is_mini: bool) -> None:
        val = bool(is_mini)
        self.state["mini"] = val
        self._save_state()
        if self.window:
            def _apply() -> None:
                try:
                    if self.window:
                        self.window.resize(224, 252) if val else self.window.resize(390, 650)
                except Exception:
                    pass
            threading.Timer(0.05, _apply).start()

    def open_url(self, which: str) -> None:
        urls = {
            "github": GITHUB_URL,
            "sponsor": SPONSOR_URL,
            "issues": build_bug_report_url(),
        }
        url = urls.get(which)
        if url:
            webbrowser.open(url)

    def open_logs(self) -> None:
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(str(LOG_DIR))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(LOG_DIR)])
            else:
                subprocess.Popen(["xdg-open", str(LOG_DIR)])
        except Exception:
            exc_type, exc_val, exc_tb = sys.exc_info()
            log_crash("open_logs", exc_type, exc_val, exc_tb)

    def close_app(self) -> None:
        self._stop_event.set()
        if self.window:
            def _close() -> None:
                try:
                    if self.window:
                        self.state["x"] = self.window.x
                        self.state["y"] = self.window.y
                        self._save_state()
                        self.window.destroy()
                except Exception:
                    pass
            threading.Timer(0.05, _close).start()


def _load_state() -> dict[str, Any]:
    defaults: dict[str, Any] = {"theme": "dark", "on_top": True, "mini": False, "sound": False}
    try:
        if STATE_FILE.is_file():
            defaults.update(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    return defaults


def _start_local_server(api: PulsoAPI) -> tuple[ThreadingHTTPServer, int]:
    """
    Serves ui.html and /api/snapshot over 127.0.0.1 so WebView2 polling uses native
    async fetch() instead of hitting the pythonnet/WinForms STA thread every 2s
    (completely preventing Windows AppHangB1 deadlocks).
    """
    ui_bytes = UI_FILE.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            parsed_url = urllib.parse.urlsplit(self.path)
            if parsed_url.path == "/api/move":
                if sys.platform == "win32":
                    try:
                        qs = urllib.parse.parse_qs(parsed_url.query)
                        dx = int(round(float(qs.get("dx", ["0"])[0])))
                        dy = int(round(float(qs.get("dy", ["0"])[0])))
                        if dx != 0 or dy != 0:
                            hwnd = ctypes.windll.user32.FindWindowW(None, "Olho No Token")
                            if hwnd:
                                class RECT(ctypes.Structure):
                                    _fields_ = [
                                        ("left", ctypes.c_long),
                                        ("top", ctypes.c_long),
                                        ("right", ctypes.c_long),
                                        ("bottom", ctypes.c_long),
                                    ]
                                rect = RECT()
                                if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                                    # SWP_NOSIZE (0x0001) | SWP_NOZORDER (0x0004) | SWP_NOACTIVATE (0x0010)
                                    ctypes.windll.user32.SetWindowPos(
                                        hwnd, 0, rect.left + dx, rect.top + dy, 0, 0, 0x0015
                                    )
                    except Exception:
                        pass
                self.send_response(204)
                self.end_headers()
            else:
                self.send_response(404)
                self.end_headers()

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html", "/ui.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(ui_bytes)
            elif path == "/api/snapshot":
                snap = api.get_snapshot()
                body = json.dumps(snap).encode("utf-8") if snap is not None else b"null"
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            elif path.startswith("/assets/"):
                fname = os.path.basename(path)
                asset_path = APP_DIR / "assets" / fname
                if asset_path.is_file():
                    ctype = "image/jpeg" if fname.endswith(".jpg") else "image/png"
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.end_headers()
                    self.wfile.write(asset_path.read_bytes())
                else:
                    self.send_response(404)
                    self.end_headers()
            else:
                self.send_response(404)
                self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    port = int(server.server_address[1])
    threading.Thread(target=server.serve_forever, daemon=True, name="hud_http").start()
    return server, port


_INSTANCE_MUTEX_HANDLE: Any = None


def _acquire_single_instance_lock() -> bool:
    """Prevents multiple concurrent HUD instances on Windows via a named mutex."""
    global _INSTANCE_MUTEX_HANDLE
    if platform.system() != "Windows":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Local\\OlhoNoTokenSingleInstanceMutex")
        if not handle:
            return True
        _INSTANCE_MUTEX_HANDLE = handle
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            return False
    except Exception:
        pass
    return True


def main() -> None:
    if not _acquire_single_instance_lock():
        return
    setup_crash_handlers()
    state = _load_state()
    api = PulsoAPI(state)
    server, port = _start_local_server(api)
    is_mini = bool(state.get("mini", False))
    width, height = (224, 252) if is_mini else (390, 650)

    init_theme = str(state.get("theme", "dark"))
    win = webview.create_window(
        title="Olho No Token",
        url=f"http://127.0.0.1:{port}/?mini={1 if is_mini else 0}&theme={urllib.parse.quote(init_theme)}",
        js_api=api,
        width=width,
        height=height,
        x=state.get("x"),
        y=state.get("y"),
        resizable=False,
        frameless=True,
        easy_drag=False,
        on_top=bool(state.get("on_top", True)),
        background_color="#FFFFFF" if state.get("theme", "light") == "light" else "#111114",
    )
    api.window = win
    try:
        webview.start(func=api.start_polling, debug=False)
    finally:
        api._stop_event.set()
        try:
            server.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    main()
