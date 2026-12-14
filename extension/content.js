(() => {
  if (document.getElementById('olli-token-hud-host')) return;

  const PROVIDERS = [
    { host: 'chatgpt.com', name: 'ChatGPT', cap: 128000, sel: '[data-message-author-role], article' },
    { host: 'chat.openai.com', name: 'ChatGPT', cap: 128000, sel: '[data-message-author-role], article' },
    { host: 'gemini.google.com', name: 'Gemini', cap: 200000, sel: 'user-query, model-response, .conversation-container' },
    { host: 'claude.ai', name: 'Claude', cap: 200000, sel: '[data-testid="user-message"], .font-claude-message, [data-is-streaming]' },
    { host: 'chat.deepseek.com', name: 'DeepSeek', cap: 128000, sel: '.ds-markdown, [class*="message"]' },
    { host: 'grok.com', name: 'Grok', cap: 128000, sel: '[class*="message"], article' },
  ];

  const host = location.hostname;
  const provider = PROVIDERS.find(p => host.includes(p.host)) || { name: 'Web IA', cap: 128000, sel: 'main' };

  function fmt(n) {
    if (n >= 1_000_000) return (n / 1_000_000).toFixed(2) + 'M';
    if (n >= 1_000) return (n / 1_000).toFixed(1) + 'k';
    return String(Math.round(n));
  }

  function estimateTokens(text) {
    if (!text) return 0;
    const clean = text.replace(/\s+/g, ' ').trim();
    if (!clean) return 0;
    // Balanced heuristic for PT-BR / EN / code (~3.8 chars per token)
    return Math.round(clean.length / 3.8);
  }

  function readConversationStats() {
    let nodes = Array.from(document.querySelectorAll(provider.sel));
    // Avoid double-counting nested matches
    nodes = nodes.filter(el => !nodes.some(other => other !== el && other.contains(el)));
    let totalText = '';
    if (nodes.length > 0) {
      totalText = nodes.map(el => el.innerText || '').join('\n');
    } else {
      const main = document.querySelector('main') || document.body;
      totalText = main ? (main.innerText || '') : '';
    }
    const tokens = estimateTokens(totalText);
    const msgs = nodes.length;
    return { tokens, msgs };
  }

  // Shadow DOM host (100% isolated from page styles)
  const container = document.createElement('div');
  container.id = 'olli-token-hud-host';
  container.style.cssText = 'position:fixed;bottom:20px;right:20px;z-index:2147483646;font-family:system-ui,-apple-system,sans-serif;';
  const shadow = container.attachShadow({ mode: 'open' });

  const imgOk = chrome.runtime.getURL('assets/mascot_ok.jpg');
  const imgWarn = chrome.runtime.getURL('assets/mascot_warn.jpg');
  const imgCrit = chrome.runtime.getURL('assets/mascot_crit.jpg');

  shadow.innerHTML = `
    <style>
      * { box-sizing: border-box; margin: 0; padding: 0; }
      :host { all: initial; }
      .card {
        width: 196px;
        padding: 9px 10px 10px 10px;
        border-radius: 16px;
        background: #141917;
        background-image: radial-gradient(rgba(0,229,153,0.08) 1px, transparent 1px);
        background-size: 12px 12px;
        border: 1.5px solid #2D3D36;
        box-shadow: 0 14px 36px rgba(0,0,0,0.52), inset 0 1px 0 rgba(255,255,255,0.06);
        color: #E8EFEA;
        font-family: "JetBrains Mono", "Cascadia Mono", Consolas, monospace;
        user-select: none;
        display: flex;
        flex-direction: column;
        gap: 6px;
      }
      .card.bubble {
        width: 58px;
        height: 58px;
        padding: 3px;
        border-radius: 50%;
        align-items: center;
        justify-content: center;
        cursor: pointer;
      }
      .card.bubble .top, .card.bubble .footer, .card.bubble .ctx-pill { display: none; }
      .card.bubble .ring-wrap { width: 50px; height: 50px; }
      .card.bubble .ring-svg { width: 50px; height: 50px; }
      .card.bubble .stage { width: 42px; height: 42px; }

      .top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 6px;
        cursor: grab;
      }
      .top:active { cursor: grabbing; }
      .brand {
        display: flex;
        align-items: center;
        gap: 5px;
        font-size: 9px;
        font-weight: 800;
        letter-spacing: 0.6px;
        color: #8FA89E;
      }
      .dot {
        width: 6px; height: 6px; border-radius: 50%;
        background: #00E599; box-shadow: 0 0 6px #00E599;
      }
      .dot.warn { background: #F5A623; box-shadow: 0 0 6px #F5A623; }
      .dot.err { background: #FF6B2B; box-shadow: 0 0 8px #FF6B2B; }

      .actions { display: flex; gap: 3px; }
      .ibtn {
        width: 20px; height: 20px; border-radius: 6px;
        border: 1px solid #263530; background: #0E1311; color: #C8D6CE;
        display: inline-flex; align-items: center; justify-content: center;
        cursor: pointer;
      }
      .ibtn:hover { border-color: #00E599; color: #00E599; }
      .ibtn svg { width: 11px; height: 11px; }

      .center { display: flex; justify-content: center; align-items: center; cursor: grab; }
      .ring-wrap {
        position: relative; width: 116px; height: 116px;
        display: flex; align-items: center; justify-content: center;
      }
      .ring-svg {
        position: absolute; inset: 0; width: 116px; height: 116px;
        transform: rotate(-90deg);
      }
      .track { fill: none; stroke: #22302B; stroke-width: 6; }
      .fill {
        fill: none; stroke: #00E599; stroke-width: 6; stroke-linecap: round;
        stroke-dasharray: 314.16; stroke-dashoffset: 314.16;
        transition: stroke-dashoffset 0.35s ease, stroke 0.25s ease;
      }
      .fill.warn { stroke: #F5A623; }
      .fill.err { stroke: #FF6B2B; }

      .stage {
        width: 94px; height: 94px; border-radius: 50%; overflow: hidden;
        background: #141918; position: relative;
      }
      .stage img {
        width: 100%; height: 100%; object-fit: cover; display: block;
        pointer-events: none;
        animation: olliFloat 3.2s ease-in-out infinite;
      }
      @keyframes olliFloat {
        0%, 100% { transform: translateY(0) scale(1.04); }
        50% { transform: translateY(-2.5px) scale(1.06); }
      }

      .ctx-pill {
        position: absolute; bottom: -6px; left: 50%; transform: translateX(-50%);
        font-size: 11px; font-weight: 800; padding: 2px 7px; border-radius: 99px;
        background: #0E1311; border: 1.5px solid #2D3D36; color: #00E599;
        white-space: nowrap; box-shadow: 0 3px 8px rgba(0,0,0,0.45);
      }
      .ctx-pill.warn { color: #F5A623; border-color: #F5A623; }
      .ctx-pill.err { color: #FF6B2B; border-color: #FF6B2B; }

      .footer { display: flex; flex-direction: column; align-items: center; gap: 4px; margin-top: 2px; }
      .badges { display: flex; gap: 4px; align-items: center; }
      .tag {
        font-size: 9px; font-weight: 700; padding: 1.5px 6px; border-radius: 5px;
        border: 1px solid #2D3D36; background: #0E1311; color: #E8EFEA;
      }
      .tag.alert {
        border-color: #FF6B2B; background: rgba(255,107,43,0.16); color: #FF6B2B;
      }
      .sub { font-size: 9px; color: #8FA89E; }
    </style>

    <div class="card" id="olli-card">
      <div class="top" id="drag-top">
        <div class="brand"><span class="dot" id="dot"></span><span>OLLI · ${provider.name.toUpperCase()}</span></div>
        <div class="actions">
          <button class="ibtn" id="btn-min" title="Minimizar para bolinha">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="5" y1="12" x2="19" y2="12"/></svg>
          </button>
          <button class="ibtn" id="btn-hide" title="Ocultar nesta aba">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
          </button>
        </div>
      </div>

      <div class="center" id="drag-center">
        <div class="ring-wrap">
          <svg class="ring-svg" viewBox="0 0 116 116">
            <circle class="track" cx="58" cy="58" r="50"/>
            <circle class="fill" id="ring" cx="58" cy="58" r="50"/>
          </svg>
          <div class="stage"><img id="mascot" src="${imgOk}" alt="Olli"/></div>
          <div class="ctx-pill" id="ctx-pill">0</div>
        </div>
      </div>

      <div class="footer">
        <div class="badges" id="badges"><span class="tag">${provider.name}</span></div>
        <div class="sub" id="sub">Estimativa local · 0 msgs</div>
      </div>
    </div>
  `;

  document.documentElement.appendChild(container);

  const card = shadow.getElementById('olli-card');
  const ring = shadow.getElementById('ring');
  const dot = shadow.getElementById('dot');
  const mascot = shadow.getElementById('mascot');
  const ctxPill = shadow.getElementById('ctx-pill');
  const badges = shadow.getElementById('badges');
  const sub = shadow.getElementById('sub');

  // Toggle bubble mode
  shadow.getElementById('btn-min').addEventListener('click', (e) => {
    e.stopPropagation();
    card.classList.add('bubble');
  });
  card.addEventListener('click', () => {
    if (card.classList.contains('bubble')) card.classList.remove('bubble');
  });
  shadow.getElementById('btn-hide').addEventListener('click', (e) => {
    e.stopPropagation();
    container.style.display = 'none';
  });

  // Smooth drag
  let dragging = false, startX = 0, startY = 0, origRight = 20, origBottom = 20;
  function onDown(e) {
    if (e.button !== 0 || e.target.closest('button')) return;
    dragging = true;
    startX = e.clientX;
    startY = e.clientY;
    origRight = parseInt(container.style.right, 10) || 20;
    origBottom = parseInt(container.style.bottom, 10) || 20;
    e.preventDefault();
  }
  shadow.getElementById('drag-top').addEventListener('mousedown', onDown);
  shadow.getElementById('drag-center').addEventListener('mousedown', onDown);
  window.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const dx = e.clientX - startX;
    const dy = e.clientY - startY;
    container.style.right = Math.max(8, Math.min(window.innerWidth - 68, origRight - dx)) + 'px';
    container.style.bottom = Math.max(8, Math.min(window.innerHeight - 68, origBottom - dy)) + 'px';
  });
  window.addEventListener('mouseup', () => { dragging = false; });

  // Respect popup show/hide preference
  chrome.storage.local.get({ olli_visible: true }, (cfg) => {
    if (cfg.olli_visible === false) container.style.display = 'none';
  });
  chrome.storage.onChanged.addListener((changes) => {
    if (changes.olli_visible) {
      container.style.display = changes.olli_visible.newValue === false ? 'none' : 'block';
    }
  });

  let lastSavedTokens = -1;
  function updateHUD() {
    const { tokens, msgs } = readConversationStats();
    const pct = Math.min(100, Math.round((tokens / provider.cap) * 100));
    const level = tokens >= provider.cap * 0.75 ? 'err' : tokens >= provider.cap * 0.4 ? 'warn' : '';

    const offset = (314.16 * (1 - pct / 100)).toFixed(1);
    ring.style.strokeDashoffset = offset;
    ring.setAttribute('class', 'fill ' + level);
    dot.className = 'dot ' + level;
    ctxPill.textContent = fmt(tokens);
    ctxPill.className = 'ctx-pill ' + level;

    const targetImg = level === 'err' ? imgCrit : level === 'warn' ? imgWarn : imgOk;
    if (mascot.src !== targetImg) mascot.src = targetImg;

    const alertTag = level === 'err' ? '<span class="tag alert">NOVO CHAT</span>' : '';
    badges.innerHTML = `<span class="tag">${provider.name}</span>${alertTag}`;
    sub.textContent = `${pct}% de ${fmt(provider.cap)} · ${msgs} msgs`;

    // Persist local telemetry by day + provider
    if (Math.abs(tokens - lastSavedTokens) >= 50) {
      lastSavedTokens = tokens;
      const dayKey = new Date().toISOString().slice(0, 10);
      const chatKey = `${provider.name}:${location.pathname.slice(0, 48)}`;
      chrome.storage.local.get({ olli_chats: {} }, (data) => {
        const chats = data.olli_chats || {};
        chats[chatKey] = {
          provider: provider.name,
          tokens,
          msgs,
          day: dayKey,
          ts: Date.now(),
        };
        chrome.storage.local.set({ olli_chats: chats });
      });
    }
  }

  let debounce = null;
  const obs = new MutationObserver(() => {
    if (debounce) return;
    debounce = setTimeout(() => { debounce = null; updateHUD(); }, 800);
  });
  obs.observe(document.body, { childList: true, subtree: true, characterData: true });

  updateHUD();
  setInterval(updateHUD, 2500);
})();
