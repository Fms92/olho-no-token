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
PIX_CONFIG_FILE = APP_DIR / "pix_config.json"

# Load shared Antigravity analyzer from token-monitor plugin
ANALYZER_PATH = (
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
def _find_claude_code_files() -> list[Path]:
    root = Path.home() / ".claude" / "projects"
    if not root.is_dir():
        return []
    return list(root.rglob("*.jsonl"))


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
    """Caches parsed transcripts by (path, mtime, size) for <5ms refreshes."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, int, dict[str, Any] | None]] = {}

    def scan(self) -> dict[str, Any]:
        now = datetime.now(analyzer.LOCAL_TZ)
        ag_files = [(f, "antigravity") for f in analyzer.find_transcript_files()]
        cc_files = [(f, "claude") for f in _find_claude_code_files()]
        all_files = ag_files + cc_files

        live_keys: set[str] = set()
        conversations: list[dict[str, Any]] = []
        latest_conv: dict[str, Any] | None = None
        latest_mtime = -1.0

        for f, kind in all_files:
            key = str(f)
            live_keys.add(key)
            try:
                st = f.stat()
                mtime, size = st.st_mtime, st.st_size
            except OSError:
                continue

            cached = self._cache.get(key)
            if cached and cached[0] == mtime and cached[1] == size:
                parsed = cached[2]
            else:
                parsed = (
                    analyzer.parse_conversation(f)
                    if kind == "antigravity"
                    else _parse_claude_code_file(f)
                )
                self._cache[key] = (mtime, size, parsed)

            if parsed:
                conversations.append(parsed)
                if mtime > latest_mtime:
                    latest_mtime = mtime
                    latest_conv = parsed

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

        active_info = None
        if latest_conv and latest_conv["events"]:
            last_ev = latest_conv["events"][-1]
            cur_ctx = last_ev["context"]
            active_info = {
                "title": latest_conv["title"],
                "model": last_ev["model"],
                "tier": last_ev["tier"],
                "context": cur_ctx,
                "peak_context": latest_conv["peak_context"],
                "bloat": (
                    "critico" if cur_ctx >= 150_000
                    else "atencao" if cur_ctx >= 80_000
                    else "ok"
                ),
                "updated_ago_s": max(0, int(time.time() - latest_mtime)),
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
            "scanned": len(all_files),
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
        while not self._stop_event.is_set():
            try:
                snap = self.scanner.scan()
                with self._lock:
                    self._latest_snapshot = snap
            except Exception:
                pass
            self._stop_event.wait(5.0)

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
