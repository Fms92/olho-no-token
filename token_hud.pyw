#!/usr/bin/env python3
"""
Pulso●IA — Floating Always-on-Top Token Monitor HUD (0 LLM tokens).

Features:
- Neo-Brutalist Light & Dark UI powered by pywebview (Edge WebView2)
- Multi-provider incremental mtime-cached scanner (Antigravity + Claude Code)
- 5h / Today / 7d / 30d windows, Cache Hit %, active context /compact meter
- Built-in local PIX BR Code (EMV + CRC16) QR Code generator via segno
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
import time
import unicodedata
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import segno
import webview

APP_DIR = Path(__file__).resolve().parent
UI_FILE = APP_DIR / "ui.html"
STATE_FILE = APP_DIR / "hud_state.json"
CACHE_FILE = APP_DIR / "scan_cache.json"
PIX_CONFIG_FILE = APP_DIR / "pix_config.json"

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
# PIX BR Code (EMVCo + CRC16-CCITT) Generator — 100% local, 0% fees
# ---------------------------------------------------------------------------
def _clean_ascii(text: str, max_len: int) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return " ".join(norm.split())[:max_len] or "PULSO IA"


def _tlv(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def _crc16_ccitt(payload: str) -> str:
    crc = 0xFFFF
    for ch in payload.encode("utf-8"):
        crc ^= ch << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def build_pix_payload(
    pix_key: str,
    amount: float,
    merchant_name: str = "PULSO IA",
    merchant_city: str = "SAO PAULO",
    txid: str = "PULSOIA",
) -> str:
    gui = _tlv("00", "br.gov.bcb.pix")
    key = _tlv("01", pix_key.strip())
    mai = _tlv("26", gui + key)
    add_data = _tlv("62", _tlv("05", _clean_ascii(txid, 25).replace(" ", "") or "***"))

    parts = [
        _tlv("00", "01"),  # Payload Format Indicator
        mai,
        _tlv("52", "0000"),  # Merchant Category Code
        _tlv("53", "986"),   # Currency BRL
    ]
    if amount and amount > 0:
        parts.append(_tlv("54", f"{amount:.2f}"))
    parts.extend([
        _tlv("58", "BR"),
        _tlv("59", _clean_ascii(merchant_name, 25)),
        _tlv("60", _clean_ascii(merchant_city, 15)),
        add_data,
    ])
    raw = "".join(parts) + "6304"
    return raw + _crc16_ccitt(raw)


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
    Fast multi-provider scanner:
    - Direct os.scandir lookup (~2ms vs ~8s rglob)
    - 31-day mtime cutoff (matches widest 30d window; always keeps newest conv)
    - Incremental byte-offset parsing for active growing transcripts (<1ms)
    - Persistent on-disk cache (scan_cache.json) for instant cold starts
    """

    CACHE_VERSION = 1
    MAX_AGE_DAYS = 31

    def __init__(self) -> None:
        # key -> (mtime, size, parsed_conv, parser_state)
        self._cache: dict[str, tuple[float, int, dict[str, Any] | None, dict[str, Any] | None]] = {}
        self._ann_cache: dict[str, tuple[int, dict[str, Any]]] = {}
        self._dirty = False
        self._last_save = 0.0
        self.loaded_from_disk = self._load_disk_cache()

    def _load_disk_cache(self) -> bool:
        if not CACHE_FILE.is_file():
            return False
        try:
            raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if raw.get("v") != self.CACHE_VERSION:
                return False
            entries = raw.get("entries") or {}
            tz = analyzer.LOCAL_TZ
            cutoff = time.time() - self.MAX_AGE_DAYS * 86400
            loaded = 0
            for key, item in entries.items():
                mtime = float(item.get("m", 0.0))
                if mtime < cutoff:
                    continue
                size = int(item.get("s", 0))
                offset = int(item.get("o", 0))
                title = str(item.get("t", ""))
                found_title = bool(item.get("ft", False))
                conv_id = str(item.get("id", ""))
                full_id = str(item.get("fid", ""))
                if not full_id and conv_id.startswith("ag:"):
                    p_obj = Path(key)
                    full_id = p_obj.parent.parent.parent.name if p_obj.parent.name == "logs" else p_obj.parent.name
                peak_ctx = int(item.get("pk", 0))
                compact_evs = item.get("e") or []
                events = [
                    {
                        "ts": datetime.fromtimestamp(ev[0], tz=tz),
                        "model": ev[1],
                        "tier": ev[2],
                        "input": ev[3],
                        "cache": ev[4],
                        "output": ev[5],
                        "total": ev[6],
                        "context": ev[7],
                    }
                    for ev in compact_evs
                ]
                parsed = (
                    {
                        "id": conv_id,
                        "full_id": full_id,
                        "title": title,
                        "events": events,
                        "peak_context": peak_ctx,
                        "verdict": "adequado",
                        "task_complexity": "media",
                        "suggestion": None,
                    }
                    if events
                    else None
                )
                pstate = {
                    "offset": offset,
                    "title": title,
                    "found_title": found_title,
                    "events": events,
                    "peak_context": peak_ctx,
                }
                self._cache[key] = (mtime, size, parsed, pstate)
                loaded += 1
            return loaded > 0
        except Exception:
            return False

    def save_disk_cache(self, force: bool = False) -> None:
        if not self._dirty:
            return
        now_t = time.time()
        if not force and (now_t - self._last_save) < 15.0:
            return
        try:
            cutoff = now_t - self.MAX_AGE_DAYS * 86400
            entries: dict[str, Any] = {}
            for key, (mtime, size, parsed, pstate) in self._cache.items():
                if mtime < cutoff:
                    continue
                events = (parsed or {}).get("events") or (pstate or {}).get("events") or []
                compact_evs = [
                    [
                        round(ev["ts"].timestamp(), 3),
                        ev["model"],
                        ev["tier"],
                        ev["input"],
                        ev["cache"],
                        ev["output"],
                        ev["total"],
                        ev["context"],
                    ]
                    for ev in events
                ]
                entries[key] = {
                    "m": mtime,
                    "s": size,
                    "o": int((pstate or {}).get("offset", size)),
                    "id": (parsed or {}).get("id", ""),
                    "fid": (parsed or {}).get("full_id", ""),
                    "t": (parsed or {}).get("title") or (pstate or {}).get("title") or "",
                    "ft": bool((pstate or {}).get("found_title", True)),
                    "pk": int((parsed or {}).get("peak_context", 0)),
                    "e": compact_evs,
                }
            tmp_file = CACHE_FILE.with_suffix(".tmp")
            tmp_file.write_text(
                json.dumps({"v": self.CACHE_VERSION, "entries": entries}, separators=(",", ":")),
                encoding="utf-8",
            )
            os.replace(tmp_file, CACHE_FILE)
            self._dirty = False
            self._last_save = now_t
        except Exception:
            pass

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

    def scan(self, max_files: int | None = None) -> dict[str, Any]:
        now = datetime.now(analyzer.LOCAL_TZ)
        cutoff = time.time() - self.MAX_AGE_DAYS * 86400
        all_discovered = self._discover_files()

        annotations = (
            analyzer.load_antigravity_annotations(self._ann_cache)
            if hasattr(analyzer, "load_antigravity_annotations")
            else {}
        )

        # Map discovered Antigravity transcripts by full UUID so we can locate the focused one even if >31d old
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

        # Only process conversations within the 31-day window (always keeping newest + currently viewed)
        recent_files = [item for item in all_discovered if item[1] >= cutoff]
        if not recent_files and all_discovered:
            recent_files = all_discovered[:1]

        target_files = recent_files[:max_files] if max_files else list(recent_files)
        if focused_ag_id and focused_ag_id in ag_item_by_id:
            focused_item = ag_item_by_id[focused_ag_id]
            focused_key = str(focused_item[0])
            if all(str(it[0]) != focused_key for it in target_files):
                target_files.insert(0, focused_item)

        has_incremental = hasattr(analyzer, "parse_conversation_incremental")

        live_keys: set[str] = set()
        conversations: list[dict[str, Any]] = []
        latest_conv: dict[str, Any] | None = None
        latest_mtime = -1.0
        focused_conv: dict[str, Any] | None = None
        focused_conv_mtime = -1.0
        external_newer_conv: dict[str, Any] | None = None
        external_newer_mtime = -1.0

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
                self._dirty = True

            if parsed:
                cid = self._ag_conv_id(f) if kind == "antigravity" else ""
                if kind == "antigravity" and cid in annotations and annotations[cid].get("title"):
                    parsed["title"] = annotations[cid]["title"]

                conversations.append(parsed)

                if mtime > latest_mtime:
                    latest_mtime = mtime
                    latest_conv = parsed

                if kind == "antigravity" and cid == focused_ag_id:
                    focused_conv = parsed
                    focused_conv_mtime = mtime
                elif focused_view_sec > 0 and mtime > focused_view_sec + 1.0:
                    # Only override focused Antigravity tab if Claude Code received a newer event
                    # OR a brand-new Antigravity conversation without an annotation yet just wrote events
                    if kind == "claude" or (kind == "antigravity" and cid not in annotations):
                        if mtime > external_newer_mtime:
                            external_newer_mtime = mtime
                            external_newer_conv = parsed

        if max_files is None:
            for stale in list(self._cache.keys()):
                if stale not in live_keys:
                    del self._cache[stale]
                    self._dirty = True
            self.save_disk_cache(force=False)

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

        active_conv = external_newer_conv or focused_conv or latest_conv
        active_mtime = (
            external_newer_mtime if external_newer_conv
            else focused_conv_mtime if focused_conv
            else latest_mtime
        )

        active_info = None
        if active_conv and active_conv["events"]:
            last_ev = active_conv["events"][-1]
            cur_ctx = last_ev["context"]
            active_info = {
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

        return {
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


# ---------------------------------------------------------------------------
# pywebview JS API Bridge
# ---------------------------------------------------------------------------
class PulsoAPI:
    def __init__(self, state: dict[str, Any]) -> None:
        self.scanner = MultiProviderScanner()
        self.state = state
        self.window: webview.Window | None = None
        self.pix_cfg = self._load_pix_config()
        self._lock = threading.Lock()
        self._latest_snapshot: dict[str, Any] | None = None
        self._stop_event = threading.Event()
        self._bg_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._bg_thread.start()

    def _poll_loop(self) -> None:
        # On cold start (no disk cache yet), publish active context immediately from top 5 recent convs
        if not self.scanner.loaded_from_disk and not self._stop_event.is_set():
            try:
                quick = self.scanner.scan(max_files=5)
                with self._lock:
                    self._latest_snapshot = quick
            except Exception:
                pass

        while not self._stop_event.is_set():
            try:
                snap = self.scanner.scan()
                with self._lock:
                    self._latest_snapshot = snap
            except Exception:
                pass
            self._stop_event.wait(1.0)

    def _load_pix_config(self) -> dict[str, str]:
        defaults = {
            "pix_key": "sua-chave-pix@exemplo.com",
            "merchant_name": "PULSO IA",
            "merchant_city": "SAO PAULO",
            "github_url": "https://github.com/seu-usuario/pulso-ia",
            "issues_url": "https://github.com/seu-usuario/pulso-ia/issues",
        }
        try:
            if PIX_CONFIG_FILE.is_file():
                defaults.update(json.loads(PIX_CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
        return defaults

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
        }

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
                        self.window.resize(320, 50) if val else self.window.resize(390, 650)
                except Exception:
                    pass
            threading.Timer(0.05, _apply).start()

    def generate_pix(self, amount: float) -> dict[str, str]:
        payload = build_pix_payload(
            pix_key=self.pix_cfg["pix_key"],
            amount=float(amount),
            merchant_name=self.pix_cfg["merchant_name"],
            merchant_city=self.pix_cfg["merchant_city"],
        )
        qr = segno.make(payload, error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="svg", xmldecl=False, border=1, dark="#111114", light="#FFFFFF")
        return {
            "payload": payload,
            "svg": buf.getvalue().decode("utf-8"),
            "merchant": self.pix_cfg["merchant_name"],
        }

    def copy_text(self, text: str) -> bool:
        try:
            subprocess.run(
                ["clip"],
                input=text.encode("utf-16le"),
                check=True,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
            return True
        except Exception:
            return False

    def open_url(self, which: str) -> None:
        url = self.pix_cfg.get(f"{which}_url")
        if url:
            webbrowser.open(url)

    def close_app(self) -> None:
        self._stop_event.set()
        self.scanner.save_disk_cache(force=True)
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
    defaults: dict[str, Any] = {"theme": "dark", "on_top": True, "mini": False}
    try:
        if STATE_FILE.is_file():
            defaults.update(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    return defaults


def main() -> None:
    state = _load_state()
    api = PulsoAPI(state)
    is_mini = bool(state.get("mini", False))
    width, height = (320, 50) if is_mini else (390, 650)

    win = webview.create_window(
        title="Olho No Token",
        url=UI_FILE.as_uri(),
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
    webview.start(debug=False)


if __name__ == "__main__":
    main()
