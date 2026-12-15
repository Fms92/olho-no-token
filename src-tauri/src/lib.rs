use chrono::{DateTime, Duration, Local, TimeZone, Utc};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{HashMap, HashSet};
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::{LogicalSize, Size, WebviewWindow};

const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
const GITHUB_URL: &str = "https://github.com/Fms92/olho-no-token";
const SPONSOR_URL: &str = "https://livepix.gg/olhonotoken";
const SENTRY_DSN: &str = "https://27b49842aaf0e6ba783c40967c644096@o4512599890395136.ingest.us.sentry.io/4512600189829120";
const MAX_AGE_SECS: i64 = 31 * 86_400;
const MAX_LOG_BYTES: u64 = 512 * 1024;

#[derive(Serialize, Deserialize, Clone)]
#[serde(default)]
struct InitState {
    theme: String,
    on_top: bool,
    mini: bool,
    sound: bool,
}

impl Default for InitState {
    fn default() -> Self {
        Self {
            theme: "dark".into(),
            on_top: true,
            mini: false,
            sound: false,
        }
    }
}

fn get_state_path() -> PathBuf {
    if let Some(local) = dirs::data_local_dir() {
        return local.join("OlhoNoToken").join("hud_state.json");
    }
    dirs::home_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join(".olho-no-token")
        .join("hud_state.json")
}

fn load_hud_state() -> InitState {
    let path = get_state_path();
    fs::read_to_string(path)
        .ok()
        .and_then(|s| serde_json::from_str::<InitState>(&s).ok())
        .unwrap_or_default()
}

fn save_hud_state(state: &InitState) -> Result<(), String> {
    let path = get_state_path();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("create_dir_all: {e}"))?;
    }
    let json = serde_json::to_string_pretty(state).map_err(|e| format!("serialize: {e}"))?;
    fs::write(path, json).map_err(|e| format!("write: {e}"))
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
    pace_tokens_per_active_day: f64,
    tiers: HashMap<String, u64>,
}

#[derive(Serialize, Clone)]
struct ActiveConv {
    title: String,
    model: String,
    tier: String,
    context: u64,
    peak_context: u64,
    bloat: String,
    updated_ago_s: i64,
}

#[derive(Serialize, Clone)]
struct Snapshot {
    at: String,
    scanned: usize,
    windows: HashMap<String, WindowStats>,
    pace_ratio: Option<f64>,
    active: Option<ActiveConv>,
    alerts: Vec<(String, String)>,
}

#[derive(Clone)]
struct UsageEvent {
    ts: DateTime<Utc>,
    input: u64,
    output: u64,
    cache_read: u64,
    context: u64,
    model: String,
    tier: String,
}

#[derive(Clone)]
struct ParsedConv {
    title: String,
    events: Vec<UsageEvent>,
    peak_context: u64,
}

#[derive(Clone)]
struct CachedFile {
    mtime_ns: u128,
    size: u64,
    parsed: Option<ParsedConv>,
}

#[derive(Clone)]
struct AnnotationInfo {
    title: Option<String>,
    view_ns: u128,
    mtime_ns: u128,
}

static FILE_CACHE: OnceLock<Mutex<HashMap<PathBuf, CachedFile>>> = OnceLock::new();

fn get_log_dir() -> PathBuf {
    if let Some(local) = dirs::data_local_dir() {
        return local.join("OlhoNoToken").join("logs");
    }
    dirs::home_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join(".olho-no-token")
        .join("logs")
}

fn sanitize_text(input: &str) -> String {
    if let Some(home) = dirs::home_dir() {
        let home_str = home.to_string_lossy();
        let slash_str = home_str.replace('\\', "/");
        return input
            .replace(home_str.as_ref(), "%USERPROFILE%")
            .replace(&slash_str, "%USERPROFILE%");
    }
    input.to_string()
}

fn install_panic_hook() {
    let default_hook = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |panic_info| {
        let log_dir = get_log_dir();
        if fs::create_dir_all(&log_dir).is_ok() {
            let log_file = log_dir.join("crash.log");
            if let Ok(meta) = fs::metadata(&log_file) {
                if meta.len() >= MAX_LOG_BYTES {
                    let backup = log_dir.join("crash.log.1");
                    let _ = fs::remove_file(&backup);
                    let _ = fs::rename(&log_file, &backup);
                }
            }
            if let Ok(mut fh) = OpenOptions::new().create(true).append(true).open(&log_file) {
                let ts = Local::now().format("%Y-%m-%d %H:%M:%S");
                let raw = format!(
                    "[{}] v{} | Rust/Tauri | {} {} | PANIC: {}\n------------------------------------------------------------\n",
                    ts,
                    APP_VERSION,
                    std::env::consts::OS,
                    std::env::consts::ARCH,
                    panic_info
                );
                let _ = fh.write_all(sanitize_text(&raw).as_bytes());
            }
        }
        default_hook(panic_info);
    }));
}

fn classify_tier(model: &str) -> &'static str {
    let m = model.to_lowercase();
    if m.contains("opus") || m.contains("high") || m.contains("pro") || m.contains("ultra") {
        "pesado"
    } else if m.contains("sonnet")
        || m.contains("carbon")
        || m.contains("medium")
        || m.contains("hydrogen")
    {
        "medio"
    } else {
        "leve"
    }
}

fn sys_time_to_ns(t: SystemTime) -> u128 {
    t.duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0)
}

fn sys_time_to_secs(t: SystemTime) -> i64 {
    t.duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

fn extract_ann_title(raw: &str) -> Option<String> {
    let start_key = "title:\"";
    let start = raw.find(start_key)? + start_key.len();
    let rest = &raw[start..];
    let mut out = String::new();
    let mut escaped = false;
    for ch in rest.chars() {
        if escaped {
            out.push(ch);
            escaped = false;
        } else if ch == '\\' {
            escaped = true;
        } else if ch == '"' {
            let trimmed = out.trim().to_string();
            return if trimmed.is_empty() {
                None
            } else {
                Some(trimmed)
            };
        } else {
            out.push(ch);
        }
    }
    None
}

fn extract_ann_view_ns(raw: &str) -> u128 {
    let key = "last_user_view_time:{seconds:";
    let Some(pos) = raw.find(key) else {
        return 0;
    };
    let rest = &raw[pos + key.len()..];
    let secs_str: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
    let secs: u128 = secs_str.parse().unwrap_or(0);
    if secs == 0 {
        return 0;
    }
    let nanos: u128 = if let Some(npos) = rest.find("nanos:") {
        let nrest = &rest[npos + "nanos:".len()..];
        let nstr: String = nrest.chars().take_while(|c| c.is_ascii_digit()).collect();
        nstr.parse().unwrap_or(0)
    } else {
        0
    };
    secs.saturating_mul(1_000_000_000).saturating_add(nanos)
}

fn load_antigravity_annotations(home: &Path) -> HashMap<String, AnnotationInfo> {
    let mut map = HashMap::new();
    let ann_dir = home.join(".gemini").join("antigravity").join("annotations");
    let Ok(entries) = fs::read_dir(&ann_dir) else {
        return map;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
            continue;
        };
        if !name.ends_with(".pbtxt") {
            continue;
        }
        let cid = name[..name.len() - 6].to_string();
        let mtime_ns = entry
            .metadata()
            .ok()
            .and_then(|m| m.modified().ok())
            .map(sys_time_to_ns)
            .unwrap_or(0);
        let Ok(raw) = fs::read_to_string(&path) else {
            continue;
        };
        map.insert(
            cid,
            AnnotationInfo {
                title: extract_ann_title(&raw),
                view_ns: extract_ann_view_ns(&raw),
                mtime_ns,
            },
        );
    }
    map
}

#[derive(Clone)]
struct DiscoveredFile {
    path: PathBuf,
    mtime_secs: i64,
    mtime_ns: u128,
    size: u64,
    kind: &'static str,
    conv_id: String,
}

fn discover_files(home: &Path) -> Vec<DiscoveredFile> {
    let mut out = Vec::new();

    // Antigravity: direct probe inside ~/.gemini/antigravity/brain/<conv_id>/...
    let ag_root = home.join(".gemini").join("antigravity").join("brain");
    if let Ok(entries) = fs::read_dir(&ag_root) {
        for entry in entries.flatten() {
            let dir = entry.path();
            if !dir.is_dir() {
                continue;
            }
            let Some(cid) = dir.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            let std_path = dir.join(".system_generated").join("logs").join("transcript.jsonl");
            let candidate = if std_path.is_file() {
                Some(std_path)
            } else {
                let legacy = dir.join("transcript.jsonl");
                if legacy.is_file() {
                    Some(legacy)
                } else {
                    None
                }
            };
            if let Some(p) = candidate {
                if let Ok(meta) = fs::metadata(&p) {
                    if let Ok(mod_t) = meta.modified() {
                        out.push(DiscoveredFile {
                            path: p,
                            mtime_secs: sys_time_to_secs(mod_t),
                            mtime_ns: sys_time_to_ns(mod_t),
                            size: meta.len(),
                            kind: "antigravity",
                            conv_id: cid.to_string(),
                        });
                    }
                }
            }
        }
    }

    // Claude Code: direct depth-2 probe inside ~/.claude/projects
    let cc_root = home.join(".claude").join("projects");
    if let Ok(entries) = fs::read_dir(&cc_root) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_file() {
                if p.extension().and_then(|e| e.to_str()) == Some("jsonl") {
                    if let Ok(meta) = fs::metadata(&p) {
                        if let Ok(mod_t) = meta.modified() {
                            out.push(DiscoveredFile {
                                path: p,
                                mtime_secs: sys_time_to_secs(mod_t),
                                mtime_ns: sys_time_to_ns(mod_t),
                                size: meta.len(),
                                kind: "claude",
                                conv_id: String::new(),
                            });
                        }
                    }
                }
            } else if p.is_dir() {
                if let Ok(sub_entries) = fs::read_dir(&p) {
                    for sub in sub_entries.flatten() {
                        let sp = sub.path();
                        if sp.is_file() && sp.extension().and_then(|e| e.to_str()) == Some("jsonl") {
                            if let Ok(meta) = fs::metadata(&sp) {
                                if let Ok(mod_t) = meta.modified() {
                                    out.push(DiscoveredFile {
                                        path: sp,
                                        mtime_secs: sys_time_to_secs(mod_t),
                                        mtime_ns: sys_time_to_ns(mod_t),
                                        size: meta.len(),
                                        kind: "claude",
                                        conv_id: String::new(),
                                    });
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Codex CLI: ~/.codex/sessions/**/*.jsonl
    let codex_root = home.join(".codex").join("sessions");
    collect_jsonl_files(&codex_root, 4, "codex", &mut out);

    // Cursor Agent/CLI: ~/.cursor/projects/**/*.jsonl
    let cursor_root = home.join(".cursor").join("projects");
    collect_jsonl_files(&cursor_root, 3, "cursor", &mut out);

    out.sort_by(|a, b| b.mtime_ns.cmp(&a.mtime_ns));
    out
}

fn collect_jsonl_files(dir: &Path, depth: usize, kind: &'static str, out: &mut Vec<DiscoveredFile>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let p = entry.path();
        if p.is_file() {
            if p.extension().and_then(|e| e.to_str()) == Some("jsonl") {
                if let Ok(meta) = fs::metadata(&p) {
                    if let Ok(mod_t) = meta.modified() {
                        out.push(DiscoveredFile {
                            path: p,
                            mtime_secs: sys_time_to_secs(mod_t),
                            mtime_ns: sys_time_to_ns(mod_t),
                            size: meta.len(),
                            kind,
                            conv_id: String::new(),
                        });
                    }
                }
            }
        } else if p.is_dir() && depth > 1 {
            collect_jsonl_files(&p, depth - 1, kind, out);
        }
    }
}

fn extract_user_title(content: &str, fallback: &str) -> String {
    let extracted = if let Some(s) = content.find("<USER_REQUEST>") {
        let rest = &content[s + "<USER_REQUEST>".len()..];
        if let Some(e) = rest.find("</USER_REQUEST>") {
            &rest[..e]
        } else {
            rest
        }
    } else {
        content
    };
    let clean: String = extracted.split_whitespace().collect::<Vec<_>>().join(" ");
    if clean.is_empty() {
        return fallback.to_string();
    }
    let chars: Vec<char> = clean.chars().collect();
    if chars.len() > 48 {
        let mut s: String = chars[..48].iter().collect();
        s.push('…');
        s
    } else {
        clean
    }
}

fn line_has_usage_marker(line: &str) -> bool {
    line.contains("\"usage\"")
        || line.contains("\"input_tokens\"")
        || line.contains("\"promptTokenCount\"")
        || line.contains("\"output_tokens\"")
        || line.contains("\"candidatesTokenCount\"")
        || line.contains("\"cache_read_tokens\"")
        || line.contains("\"cache_read_input_tokens\"")
        || line.contains("\"cachedContentTokenCount\"")
}

fn parse_transcript_file(item: &DiscoveredFile) -> Option<ParsedConv> {
    let file = File::open(&item.path).ok()?;
    let reader = BufReader::new(file);
    let fallback_ts = Utc
        .timestamp_opt(item.mtime_secs, 0)
        .single()
        .unwrap_or_else(Utc::now);

    let short_id: String = if item.conv_id.len() >= 8 {
        item.conv_id[..8].to_string()
    } else if !item.conv_id.is_empty() {
        item.conv_id.clone()
    } else {
        item.path
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or("conv")
            .chars()
            .take(32)
            .collect()
    };

    let mut title = match item.kind {
        "claude" => format!("[Claude] {}", short_id),
        "codex" => format!("[Codex] {}", short_id),
        "cursor" => format!("[Cursor] {}", short_id),
        _ => format!("Conversa {}", short_id),
    };
    let mut found_title = matches!(item.kind, "claude" | "codex" | "cursor");
    let mut events = Vec::new();
    let mut peak_context: u64 = 0;

    for line_res in reader.lines() {
        let Ok(line) = line_res else {
            continue;
        };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let want_title = !found_title && trimmed.contains("\"USER_INPUT\"");
        let want_usage = line_has_usage_marker(trimmed);
        if !want_title && !want_usage {
            continue;
        }
        let Ok(v) = serde_json::from_str::<Value>(trimmed) else {
            continue;
        };

        if want_title && v.get("type").and_then(|x| x.as_str()) == Some("USER_INPUT") {
            if let Some(c) = v.get("content").and_then(|x| x.as_str()) {
                title = extract_user_title(c, &title);
                found_title = true;
            }
        }
        if !want_usage {
            continue;
        }

        let src = v
            .get("usage")
            .or_else(|| v.get("message").and_then(|m| m.get("usage")))
            .filter(|u| u.is_object())
            .unwrap_or(&v);

        let inp = src
            .get("input_tokens")
            .or_else(|| src.get("promptTokenCount"))
            .and_then(|x| x.as_u64())
            .unwrap_or(0);
        let out = src
            .get("output_tokens")
            .or_else(|| src.get("candidatesTokenCount"))
            .and_then(|x| x.as_u64())
            .unwrap_or(0);
        let cache_r = src
            .get("cache_read_tokens")
            .or_else(|| src.get("cache_read_input_tokens"))
            .or_else(|| src.get("cachedContentTokenCount"))
            .and_then(|x| x.as_u64())
            .unwrap_or(0);
        let cache_w = src
            .get("cache_creation_input_tokens")
            .and_then(|x| x.as_u64())
            .unwrap_or(0);

        if inp + out + cache_r + cache_w == 0 {
            continue;
        }

        let model = v
            .get("model")
            .or_else(|| v.get("message").and_then(|m| m.get("model")))
            .and_then(|x| x.as_str())
            .unwrap_or(if item.kind == "claude" {
                "Claude Code"
            } else {
                "Antigravity"
            })
            .to_string();

        let ts = v
            .get("created_at")
            .or_else(|| v.get("timestamp"))
            .and_then(|x| x.as_str())
            .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
            .map(|dt| dt.with_timezone(&Utc))
            .unwrap_or(fallback_ts);

        let tier = classify_tier(&model).to_string();
        let input_eff = inp + cache_w;
        let ctx = input_eff + cache_r;
        if ctx > peak_context {
            peak_context = ctx;
        }

        events.push(UsageEvent {
            ts,
            input: input_eff,
            output: out,
            cache_read: cache_r,
            context: ctx,
            model,
            tier,
        });
    }

    if events.is_empty() {
        return None;
    }

    Some(ParsedConv {
        title,
        events,
        peak_context,
    })
}

fn aggregate(convs: &[ParsedConv], now: DateTime<Utc>, since: DateTime<Utc>) -> WindowStats {
    let mut s = WindowStats::default();
    let mut active_days: HashSet<chrono::NaiveDate> = HashSet::new();

    for c in convs {
        for e in &c.events {
            if e.ts < since {
                continue;
            }
            s.input_tokens += e.input;
            s.output_tokens += e.output;
            s.cache_read_tokens += e.cache_read;
            s.calls += 1;
            active_days.insert(e.ts.with_timezone(&Local).date_naive());
            *s.tiers.entry(e.tier.clone()).or_insert(0) += 1;
        }
    }

    s.total_tokens = s.input_tokens + s.output_tokens + s.cache_read_tokens;
    if s.total_tokens > 0 {
        s.cache_hit_pct = ((s.cache_read_tokens as f64 / s.total_tokens as f64) * 1000.0).round() / 10.0;
    }
    let hours = ((now - since).num_seconds() as f64 / 3600.0).max(1.0);
    s.pace_tokens_per_hour = (((s.input_tokens + s.output_tokens) as f64 / hours) * 10.0).round() / 10.0;
    let days = active_days.len().max(1) as f64;
    s.pace_tokens_per_active_day = ((s.total_tokens as f64 / days) * 10.0).round() / 10.0;
    s
}

fn fmt_tokens(n: u64) -> String {
    if n >= 1_000_000 {
        format!("{:.2}M", n as f64 / 1_000_000.0)
    } else if n >= 1_000 {
        format!("{:.1}k", n as f64 / 1_000.0)
    } else {
        n.to_string()
    }
}

#[tauri::command]
fn get_init_state() -> InitState {
    load_hud_state()
}

#[tauri::command]
async fn get_snapshot() -> Result<Snapshot, String> {
    tauri::async_runtime::spawn_blocking(get_snapshot_sync)
        .await
        .map_err(|e| format!("snapshot task failed: {e}"))
}

fn get_snapshot_sync() -> Snapshot {
    let now = Utc::now();
    let now_secs = now.timestamp();
    let cutoff = now_secs - MAX_AGE_SECS;

    let Some(home) = dirs::home_dir() else {
        return Snapshot {
            at: Local::now().format("%H:%M:%S").to_string(),
            scanned: 0,
            windows: HashMap::new(),
            pace_ratio: None,
            active: None,
            alerts: Vec::new(),
        };
    };

    let all_discovered = discover_files(&home);
    let annotations = load_antigravity_annotations(&home);

    let mut ag_by_id: HashMap<String, &DiscoveredFile> = HashMap::new();
    for item in &all_discovered {
        if item.kind == "antigravity" {
            ag_by_id.insert(item.conv_id.clone(), item);
        }
    }

    let mut focused_ag_id: Option<String> = None;
    let mut focused_view_secs: i64 = -1;
    let mut focused_rank: (u128, u128) = (0, 0);
    for (cid, info) in &annotations {
        if !ag_by_id.contains_key(cid) {
            continue;
        }
        let rank = (info.view_ns, info.mtime_ns);
        if rank > focused_rank {
            focused_rank = rank;
            focused_ag_id = Some(cid.clone());
            let best_ns = if info.view_ns > 0 { info.view_ns } else { info.mtime_ns };
            focused_view_secs = (best_ns / 1_000_000_000) as i64;
        }
    }

    let mut target_files: Vec<DiscoveredFile> = all_discovered
        .iter()
        .filter(|it| it.mtime_secs >= cutoff)
        .cloned()
        .collect();
    if target_files.is_empty() {
        if let Some(first) = all_discovered.first() {
            target_files.push(first.clone());
        }
    }
    if let Some(ref fid) = focused_ag_id {
        if let Some(fitem) = ag_by_id.get(fid) {
            if !target_files.iter().any(|t| t.path == fitem.path) {
                target_files.insert(0, (*fitem).clone());
            }
        }
    }

    let cache_mutex = FILE_CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    let mut cache = cache_mutex.lock().unwrap_or_else(|e| e.into_inner());

    let mut live_keys: HashSet<PathBuf> = HashSet::new();
    let mut conversations: Vec<ParsedConv> = Vec::new();
    let mut latest_conv: Option<(ParsedConv, i64)> = None;
    let mut focused_conv: Option<(ParsedConv, i64)> = None;
    let mut external_newer: Option<(ParsedConv, i64)> = None;

    for item in &target_files {
        live_keys.insert(item.path.clone());
        let parsed_opt = match cache.get(&item.path) {
            Some(c) if c.mtime_ns == item.mtime_ns && c.size == item.size => c.parsed.clone(),
            _ => {
                let parsed = parse_transcript_file(item);
                cache.insert(
                    item.path.clone(),
                    CachedFile {
                        mtime_ns: item.mtime_ns,
                        size: item.size,
                        parsed: parsed.clone(),
                    },
                );
                parsed
            }
        };

        if let Some(mut conv) = parsed_opt {
            if item.kind == "antigravity" {
                if let Some(ann) = annotations.get(&item.conv_id) {
                    if let Some(ref t) = ann.title {
                        conv.title = t.clone();
                    }
                }
            }

            if latest_conv
                .as_ref()
                .map(|(_, mt)| item.mtime_secs > *mt)
                .unwrap_or(true)
            {
                latest_conv = Some((conv.clone(), item.mtime_secs));
            }

            if item.kind == "antigravity" && focused_ag_id.as_deref() == Some(item.conv_id.as_str()) {
                focused_conv = Some((conv.clone(), item.mtime_secs));
            } else if focused_view_secs > 0 && item.mtime_secs > focused_view_secs + 1 {
                if item.kind == "claude"
                    || (item.kind == "antigravity" && !annotations.contains_key(&item.conv_id))
                {
                    if external_newer
                        .as_ref()
                        .map(|(_, mt)| item.mtime_secs > *mt)
                        .unwrap_or(true)
                    {
                        external_newer = Some((conv.clone(), item.mtime_secs));
                    }
                }
            }

            conversations.push(conv);
        }
    }

    cache.retain(|k, _| live_keys.contains(k));
    drop(cache);

    let local_now = Local::now();
    let start_today_local = local_now
        .date_naive()
        .and_hms_opt(0, 0, 0)
        .and_then(|ndt| Local.from_local_datetime(&ndt).single())
        .map(|dt| dt.with_timezone(&Utc))
        .unwrap_or_else(|| now - Duration::hours(24));

    let w5 = aggregate(&conversations, now, now - Duration::hours(5));
    let w_today = aggregate(&conversations, now, start_today_local);
    let w7 = aggregate(&conversations, now, now - Duration::days(7));
    let w30 = aggregate(&conversations, now, now - Duration::days(30));

    let pace_ratio = if w7.pace_tokens_per_active_day > 0.0 {
        Some(((w_today.total_tokens as f64 / w7.pace_tokens_per_active_day) * 100.0).round() / 100.0)
    } else {
        None
    };

    let chosen = external_newer.or(focused_conv).or(latest_conv);
    let active = chosen.and_then(|(conv, mtime_secs)| {
        let last = conv.events.last()?;
        let ctx = last.context;
        let bloat = if ctx >= 150_000 {
            "critico"
        } else if ctx >= 80_000 {
            "atencao"
        } else {
            "ok"
        };
        Some(ActiveConv {
            title: conv.title,
            model: last.model.clone(),
            tier: last.tier.clone(),
            context: ctx,
            peak_context: conv.peak_context,
            bloat: bloat.into(),
            updated_ago_s: (now_secs - mtime_secs).max(0),
        })
    });

    let mut alerts = Vec::new();
    if let Some(ref a) = active {
        if a.bloat == "critico" {
            alerts.push((
                "err".into(),
                format!("Contexto crítico ({}) — rode /compact", fmt_tokens(a.context)),
            ));
        } else if a.bloat == "atencao" {
            alerts.push((
                "warn".into(),
                format!("Contexto em {} — considere /compact", fmt_tokens(a.context)),
            ));
        }
    }
    if alerts.is_empty() {
        if let Some(r) = pace_ratio {
            if r >= 1.5 {
                alerts.push(("warn".into(), format!("Ritmo hoje {:.1}x acima da média 7d", r)));
            }
        }
    }
    if alerts.is_empty() {
        alerts.push((
            "ok".into(),
            format!("Cache em {:.1}% · Ritmo e modelos saudáveis", w7.cache_hit_pct),
        ));
    }

    let mut windows = HashMap::new();
    windows.insert("5h".into(), w5);
    windows.insert("today".into(), w_today);
    windows.insert("7d".into(), w7);
    windows.insert("30d".into(), w30);

    Snapshot {
        at: local_now.format("%H:%M:%S").to_string(),
        scanned: target_files.len(),
        windows,
        pace_ratio,
        active,
        alerts,
    }
}

#[tauri::command]
fn set_theme(theme: String) -> Result<(), String> {
    let mut state = load_hud_state();
    state.theme = theme;
    save_hud_state(&state)
}

#[tauri::command]
fn set_sound(enabled: bool) -> Result<(), String> {
    let mut state = load_hud_state();
    state.sound = enabled;
    save_hud_state(&state)
}

#[tauri::command]
fn set_on_top(window: WebviewWindow, enabled: bool) -> Result<(), String> {
    window
        .set_always_on_top(enabled)
        .map_err(|e| format!("set_always_on_top: {e}"))?;
    let mut state = load_hud_state();
    state.on_top = enabled;
    save_hud_state(&state)
}

#[tauri::command]
fn set_mode(window: WebviewWindow, is_mini: bool) -> Result<(), String> {
    let size = if is_mini {
        LogicalSize::new(224.0, 252.0)
    } else {
        LogicalSize::new(376.0, 640.0)
    };
    window
        .set_size(Size::Logical(size))
        .map_err(|e| format!("set_size: {e}"))?;
    let mut state = load_hud_state();
    state.mini = is_mini;
    save_hud_state(&state)
}

#[tauri::command]
fn open_url(which: String) -> Result<(), String> {
    let url = match which.as_str() {
        "sponsor" => SPONSOR_URL.to_string(),
        "issues" => format!(
            "{}/issues/new?template=bug_report.yml&version=v{}+%28Desktop%29&os={}+{}",
            GITHUB_URL,
            APP_VERSION,
            std::env::consts::OS,
            std::env::consts::ARCH
        ),
        _ => GITHUB_URL.to_string(),
    };
    open::that(url).map_err(|e| format!("open_url: {e}"))
}

#[tauri::command]
fn open_logs() -> Result<(), String> {
    let dir = get_log_dir();
    fs::create_dir_all(&dir).map_err(|e| format!("create_dir_all: {e}"))?;
    open::that(&dir).map_err(|e| format!("open_logs: {e}"))
}

#[tauri::command]
fn close_app(window: WebviewWindow) {
    let _ = window.close();
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let _sentry_guard = if std::env::var("OLHO_DISABLE_SENTRY").as_deref() != Ok("1") {
        Some(sentry::init((
            SENTRY_DSN,
            sentry::ClientOptions {
                release: Some(format!("olho-no-token-tauri@{}", APP_VERSION).into()),
                send_default_pii: false,
                ..Default::default()
            },
        )))
    } else {
        None
    };
    install_panic_hook();
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            get_init_state,
            get_snapshot,
            set_theme,
            set_sound,
            set_on_top,
            set_mode,
            open_url,
            open_logs,
            close_app
        ])
        .run(tauri::generate_context!())
        .expect("error while running Olho No Token");
}
