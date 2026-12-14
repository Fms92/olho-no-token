function fmt(n) {
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(2) + 'M';
  if (n >= 1_000) return (n / 1_000).toFixed(1) + 'k';
  return String(Math.round(n));
}

const chk = document.getElementById('chk-visible');
chrome.storage.local.get({ olli_visible: true, olli_chats: {} }, (data) => {
  chk.checked = data.olli_visible !== false;

  const today = new Date().toISOString().slice(0, 10);
  const chats = Object.values(data.olli_chats || {});
  const todayChats = chats.filter(c => c.day === today);

  const totalToday = todayChats.reduce((acc, c) => acc + (c.tokens || 0), 0);
  document.getElementById('today-total').textContent = fmt(totalToday) + ' tokens';
  document.getElementById('chats-count').textContent =
    `${todayChats.length} conversa(s) hoje · ${chats.length} no histórico`;

  const byProv = {};
  for (const c of todayChats) {
    byProv[c.provider] = (byProv[c.provider] || 0) + (c.tokens || 0);
  }
  const entries = Object.entries(byProv).sort((a, b) => b[1] - a[1]);
  if (entries.length > 0) {
    const box = document.getElementById('by-provider');
    box.innerHTML =
      '<div class="label" style="margin-bottom:5px;">Por plataforma (hoje)</div>' +
      entries
        .map(([name, toks]) => `<div class="row"><span>${name}</span><span class="mono">${fmt(toks)}</span></div>`)
        .join('');
  }
});

chk.addEventListener('change', () => {
  chrome.storage.local.set({ olli_visible: chk.checked });
});
