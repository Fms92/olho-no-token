use chrono::{DateTime, Duration, Local, Utc};
use qrcode::{render::svg, QrCode};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;
use tauri::{LogicalSize, Size, WebviewWindow};
use walkdir::WalkDir;

#[derive(Serialize, Deserialize, Clone)]
struct InitState {
    theme: String,
    on_top: bool,
    mini: bool,
}

#[derive(Serialize, Clone, Default)]
struct WindowStats {
    input_tokens: u64,
    output_tokens: u64,
    cache_read_tokens: u64,
    total_tokens: u64,
    cache_hit_pct: f64,
    calls: u64,
    pace_tokens_per_hour: f64,
    tiers: HashMap<String, u64>,
}

#[derive(Serialize, Clone)]
struct ActiveConv {
    title: String,
    model: String,
    tier: String,
    context: u64,
    bloat: String,
    updated_ago_s: i64,
}

#[derive(Serialize, Clone)]
struct Snapshot {
    at: String,
    windows: HashMap<String, WindowStats>,
    pace_ratio: f64,
    active: Option<ActiveConv>,
    alerts: Vec<(String, String)>,
}

#[derive(Serialize)]
struct PixResponse {
    payload: String,
    svg: String,
    merchant: String,
}

#[derive(Deserialize)]
struct PixConfig {
    pix_key: String,
    merchant_name: String,
    merchant_city: String,
    github_url: String,
    issues_url: String,
}

fn load_pix_config() -> PixConfig {
    let default_cfg = PixConfig {
        pix_key: "sua-chave-pix@exemplo.com".into(),
        merchant_name: "OLHO NO TOKEN".into(),
        merchant_city: "SAO PAULO".into(),
        github_url: "https://github.com/SEU-USUARIO/olho-no-token".into(),
        issues_url: "https://github.com/SEU-USUARIO/olho-no-token/issues".into(),
    };
    if let Ok(raw) = fs::read_to_string("pix_config.json") {
        serde_json::from_str(&raw).unwrap_or(default_cfg)
    } else {
        default_cfg
    }
}

fn crc16_ccitt(data: &[u8]) -> u16 {
    let mut crc: u16 = 0xFFFF;
    for &b in data {
        crc ^= (b as u16) << 8;
        for _ in 0..8 {
            if (crc & 0x8000) != 0 {
                crc = (crc << 1) ^ 0x1021;
            } else {
                crc <<= 1;
            }
        }
    }
    crc
}

fn tlv(id: &str, val: &str) -> String {
    format!("{}{:02}{}", id, val.len(), val)
}

fn build_pix_payload(key: &str, merchant: &str, city: &str, amount: f64) -> String {
    let gui = tlv("00", "br.gov.bcb.pix");
    let k = tlv("01", key);
    let mai = tlv("26", &format!("{}{}", gui, k));
    let amt_str = format!("{:.2}", amount);
    let m_name: String = merchant.chars().take(25).collect();
    let m_city: String = city.chars().take(15).collect();
    let base = format!(
        "{}{}{}{}{}{}{}{}{}{}6304",
        tlv("00", "01"),
        mai,
        tlv("52", "0000"),
        tlv("53", "986"),
        tlv("54", &amt_str),
        tlv("58", "BR"),
        tlv("59", &m_name),
        tlv("60", &m_city),
        tlv("62", &tlv("05", "***")),
        ""
    );
    let crc = crc16_ccitt(base.as_bytes());
    format!("{}{:04X}", base, crc)
}

fn classify_tier(model: &str) -> &'static str {
    let m = model.to_lowercase();
    if m.contains("opus") || m.contains("high") || m.contains("pro") {
        "pesado"
    } else if m.contains("sonnet") || m.contains("carbon") || m.contains("medium") {
        "medio"
    } else {
        "leve"
    }
}

struct UsageEvent {
    ts: DateTime<Utc>,
    input: u64,
    output: u64,
    cache_read: u64,
    model: String,
    title: String,
}

fn scan_events() -> Vec<UsageEvent> {
    let mut events = Vec::new();
    let Some(home) = dirs::home_dir() else {
        return events;
    };
    let roots: Vec<PathBuf> = vec![
        home.join(".gemini").join("antigravity").join("brain"),
        home.join(".claude").join("projects"),
    ];

    for root in roots {
        if !root.exists() {
            continue;
        }
        for entry in WalkDir::new(root).into_iter().filter_map(|e| e.ok()) {
            let path = entry.path();
            if !path.is_file() {
                continue;
            }
            let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            if name != "transcript.jsonl" && !name.ends_with(".jsonl") {
                continue;
            }
            let Ok(content) = fs::read_to_string(path) else {
                continue;
            };
            let fallback_ts = entry
                .metadata()
                .ok()
                .and_then(|m| m.modified().ok())
                .map(DateTime::<Utc>::from)
                .unwrap_or_else(Utc::now);

            for line in content.lines() {
                let Ok(v) = serde_json::from_str::<Value>(line) else {
                    continue;
                };
                let usage = v
                    .get("usage")
                    .or_else(|| v.get("message").and_then(|m| m.get("usage")));
                let Some(u) = usage else {
                    continue;
                };
                let input = u
                    .get("input_tokens")
                    .or_else(|| u.get("promptTokenCount"))
                    .and_then(|x| x.as_u64())
                    .unwrap_or(0);
                let output = u
                    .get("output_tokens")
                    .or_else(|| u.get("candidatesTokenCount"))
                    .and_then(|x| x.as_u64())
                    .unwrap_or(0);
                let cache_read = u
                    .get("cache_read_input_tokens")
                    .or_else(|| u.get("cachedContentTokenCount"))
                    .and_then(|x| x.as_u64())
                    .unwrap_or(0);
                if input + output + cache_read == 0 {
                    continue;
                }
                let model = v
                    .get("model")
                    .or_else(|| v.get("message").and_then(|m| m.get("model")))
                    .and_then(|x| x.as_str())
                    .unwrap_or("Desconhecido")
                    .to_string();
                let ts = v
                    .get("timestamp")
                    .and_then(|x| x.as_str())
                    .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
                    .map(|dt| dt.with_timezone(&Utc))
                    .unwrap_or(fallback_ts);
                events.push(UsageEvent {
                    ts,
                    input,
                    output,
                    cache_read,
                    model,
                    title: name.to_string(),
                });
            }
        }
    }
    events.sort_by_key(|e| e.ts);
    events
}

fn aggregate(events: &[UsageEvent], since: DateTime<Utc>, hours: f64) -> WindowStats {
    let mut s = WindowStats::default();
    for e in events.iter().filter(|e| e.ts >= since) {
        s.input_tokens += e.input;
        s.output_tokens += e.output;
        s.cache_read_tokens += e.cache_read;
        s.calls += 1;
        *s.tiers.entry(classify_tier(&e.model).into()).or_insert(0) += 1;
    }
    s.total_tokens = s.input_tokens + s.output_tokens + s.cache_read_tokens;
    if s.total_tokens > 0 {
        s.cache_hit_pct = (s.cache_read_tokens as f64 / s.total_tokens as f64) * 100.0;
    }
    let eff = (s.input_tokens + s.output_tokens) as f64;
    s.pace_tokens_per_hour = eff / hours.max(1.0);
    s
}

#[tauri::command]
fn get_init_state() -> InitState {
    InitState {
        theme: "dark".into(),
        on_top: true,
        mini: false,
    }
}

#[tauri::command]
fn get_snapshot() -> Snapshot {
    let now = Utc::now();
    let events = scan_events();
    let mut windows = HashMap::new();
    let w5 = aggregate(&events, now - Duration::hours(5), 5.0);
    let w_today = aggregate(&events, now - Duration::hours(24), 24.0);
    let w7 = aggregate(&events, now - Duration::days(7), 168.0);
    let w30 = aggregate(&events, now - Duration::days(30), 720.0);

    let pace_ratio = if w7.pace_tokens_per_hour > 0.0 {
        w5.pace_tokens_per_hour / w7.pace_tokens_per_hour
    } else {
        0.0
    };

    let active = events.last().map(|e| {
        let ctx = e.input + e.cache_read;
        let bloat = if ctx >= 150_000 {
            "critico"
        } else if ctx >= 100_000 {
            "atencao"
        } else {
            "ok"
        };
        ActiveConv {
            title: e.title.clone(),
            model: e.model.clone(),
            tier: classify_tier(&e.model).into(),
            context: ctx,
            bloat: bloat.into(),
            updated_ago_s: (now - e.ts).num_seconds().max(0),
        }
    });

    let mut alerts = Vec::new();
    if let Some(ref a) = active {
        if a.bloat == "critico" {
            alerts.push(("err".into(), "Contexto acima de 150k — rode /compact".into()));
        } else if a.bloat == "atencao" {
            alerts.push(("warn".into(), "Contexto acima de 100k — considere /compact".into()));
        }
    }

    windows.insert("5h".into(), w5);
    windows.insert("today".into(), w_today);
    windows.insert("7d".into(), w7);
    windows.insert("30d".into(), w30);

    Snapshot {
        at: Local::now().format("%H:%M:%S").to_string(),
        windows,
        pace_ratio,
        active,
        alerts,
    }
}

#[tauri::command]
fn set_theme(_theme: String) {}

#[tauri::command]
fn set_on_top(window: WebviewWindow, enabled: bool) {
    let _ = window.set_always_on_top(enabled);
}

#[tauri::command]
fn set_mode(window: WebviewWindow, is_mini: bool) {
    let size = if is_mini {
        LogicalSize::new(340.0, 46.0)
    } else {
        LogicalSize::new(376.0, 640.0)
    };
    let _ = window.set_size(Size::Logical(size));
}

#[tauri::command]
fn generate_pix(amount: f64) -> PixResponse {
    let cfg = load_pix_config();
    let payload = build_pix_payload(&cfg.pix_key, &cfg.merchant_name, &cfg.merchant_city, amount);
    let svg_str = QrCode::new(payload.as_bytes())
        .map(|code| code.render::<svg::Color>().min_dimensions(160, 160).build())
        .unwrap_or_default();
    PixResponse {
        payload,
        svg: svg_str,
        merchant: cfg.merchant_name,
    }
}

#[tauri::command]
fn open_url(which: String) {
    let cfg = load_pix_config();
    let url = if which == "issues" {
        cfg.issues_url
    } else {
        cfg.github_url
    };
    let _ = open::that(url);
}

#[tauri::command]
fn close_app(window: WebviewWindow) {
    let _ = window.close();
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            get_init_state,
            get_snapshot,
            set_theme,
            set_on_top,
            set_mode,
            generate_pix,
            open_url,
            close_app
        ])
        .run(tauri::generate_context!())
        .expect("error while running Olho No Token");
}
