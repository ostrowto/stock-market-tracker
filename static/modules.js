/* Optional Third-Party Inspired Modules (MIT) Controller — v6.9 */
(function () {
  const LS_KEY = 'smt_optional_modules_v1';
  const LS_ASKED_KEY = 'smt_optional_modules_prompted_v1';

  let catalog = [];
  let state = {
    revelio_signals: false,
    candlestick_ohlc_bak: false,
    motivewave_trend: false,
    zigzag_fibonacci: false,
  };
  let isAuth = false;
  let profileName = null;
  let loaded = false;

  function lang() {
    return (window.SMT_I18N && window.SMT_I18N.getLang) ? window.SMT_I18N.getLang() : 'en';
  }
  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function readLocal() {
    try {
      const raw = localStorage.getItem(LS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') return parsed;
      }
    } catch (e) {}
    return null;
  }
  function writeLocal(st) {
    try { localStorage.setItem(LS_KEY, JSON.stringify(st)); } catch (e) {}
  }

  function applyLocalFallback() {
    const loc = readLocal();
    if (loc) {
      Object.keys(state).forEach(k => {
        if (k in loc) state[k] = !!loc[k];
      });
    }
  }
  applyLocalFallback();

  function dispatchChange() {
    updateBadge();
    try {
      window.dispatchEvent(new CustomEvent('smt:modules-changed', { detail: { enabled: { ...state }, catalog, isAuth } }));
    } catch (e) {}
  }

  function updateBadge() {
    const keys = catalog.length ? catalog.map(m => m.id) : Object.keys(state);
    const total = keys.length || 4;
    const cnt = keys.filter(k => !!state[k]).length;
    const badge = document.getElementById('smt-mod-count');
    if (badge) {
      badge.textContent = `${cnt}/${total}`;
      badge.style.background = cnt > 0 ? '#2f7d42' : '#746753';
    }
  }

  async function init() {
    try {
      const res = await fetch('/api/modules');
      if (!res.ok) { loaded = true; dispatchChange(); return; }
      const d = await res.json();
      catalog = Array.isArray(d.catalog) ? d.catalog : [];
      isAuth = !!d.authenticated;
      profileName = d.profile_name || null;
      if (isAuth && d.enabled && typeof d.enabled === 'object') {
        state = { ...state, ...d.enabled };
        writeLocal(state);
      } else {
        const loc = readLocal();
        if (loc) state = { ...state, ...loc };
      }
    } catch (e) {
      applyLocalFallback();
    }
    loaded = true;
    dispatchChange();
  }

  async function setEnabled(partial) {
    state = { ...state, ...partial };
    writeLocal(state);
    try { localStorage.setItem(LS_ASKED_KEY, '1'); } catch (e) {}
    dispatchChange();
    renderModalBody();
    try {
      await fetch('/api/modules', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: state }),
      });
    } catch (e) {}
  }

  function ensureModal() {
    let dlg = document.getElementById('smt-modules-modal');
    if (dlg) return dlg;
    dlg = document.createElement('dialog');
    dlg.id = 'smt-modules-modal';
    dlg.style.cssText = 'border:1px solid #d7cbb4;border-radius:14px;padding:18px 20px;max-width:640px;width:92vw;background:#fffaf0;color:#2b2319;box-shadow:0 20px 50px rgba(30,24,18,.28);font-family:"Segoe UI",system-ui,sans-serif';
    dlg.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px">
        <h3 style="margin:0;font-size:1.08rem" id="smt-mod-title">🧩 Optional Modules (Open-Source MIT)</h3>
        <button type="button" id="smt-mod-close" style="border:1px solid #d7cbb4;background:#f4ecdc;border-radius:8px;padding:4px 10px;cursor:pointer;font-weight:700">✕</button>
      </div>
      <p style="margin:0 0 12px;font-size:.83rem;color:#665947;line-height:1.45" id="smt-mod-intro"></p>
      <div id="smt-mod-list" style="display:flex;flex-direction:column;gap:9px"></div>
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-top:14px;padding-top:10px;border-top:1px solid #e6dac2">
        <span style="font-size:.73rem;color:#665947" id="smt-mod-storage-note"></span>
        <div style="display:flex;gap:6px">
          <button type="button" id="smt-mod-off-all" style="border:1px solid #d7cbb4;background:#f4ecdc;border-radius:8px;padding:6px 11px;cursor:pointer;font-size:.78rem;font-weight:700"></button>
          <button type="button" id="smt-mod-on-all" style="border:1px solid #2f7d42;background:#2f7d42;color:#fff;border-radius:8px;padding:6px 12px;cursor:pointer;font-size:.78rem;font-weight:700"></button>
        </div>
      </div>`;
    document.body.appendChild(dlg);
    dlg.querySelector('#smt-mod-close').onclick = () => dlg.close();
    const setAll = (val) => {
      const patch = {};
      const keys = catalog.length ? catalog.map(m => m.id) : Object.keys(state);
      keys.forEach(k => { patch[k] = val; });
      return setEnabled(patch);
    };
    dlg.querySelector('#smt-mod-off-all').onclick = () => setAll(false);
    dlg.querySelector('#smt-mod-on-all').onclick = () => setAll(true);
    dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
    return dlg;
  }

  function renderModalBody() {
    const dlg = document.getElementById('smt-modules-modal');
    if (!dlg) return;
    const L = lang();
    dlg.querySelector('#smt-mod-title').textContent =
      L === 'pl' ? '🧩 Moduły opcjonalne (inspiracje MIT)'
        : (L === 'de' ? '🧩 Optionale Module (MIT-Inspirationen)' : '🧩 Optional Modules (MIT Inspirations)');
    dlg.querySelector('#smt-mod-intro').textContent =
      L === 'pl' ? 'Funkcje podstawowe (notowania, MariaDB, Rozkład Godzinowy, Deutsche Börse, portfel) działają zawsze. Poniżej zdecyduj, które dodatkowe moduły koncepcyjne zaczerpnięte z projektów open-source (MIT) chcesz włączyć:'
        : (L === 'de' ? 'Kernfunktionen (Kurse, MariaDB, Stundenverteilung, Deutsche Börse, Depot) sind immer aktiv. Wählen Sie unten, welche optionalen MIT-Module Sie zusätzlich aktivieren möchten:'
          : 'Core features (quotes, MariaDB, Hourly Distribution, Deutsche Börse, portfolio) are always on. Choose below which optional MIT-inspired open-source modules you want to enable:');
    dlg.querySelector('#smt-mod-off-all').textContent =
      L === 'pl' ? 'Wyłącz wszystkie' : (L === 'de' ? 'Alle aus' : 'Disable all');
    dlg.querySelector('#smt-mod-on-all').textContent =
      L === 'pl' ? 'Włącz wszystkie' : (L === 'de' ? 'Alle an' : 'Enable all');
    dlg.querySelector('#smt-mod-storage-note').textContent = isAuth
      ? (L === 'pl' ? `Zapisano w profilu PIN: ${profileName}` : `Saved in PIN profile: ${profileName}`)
      : (L === 'pl' ? 'Tryb gościa: zapis lokalny w przeglądarce (po zalogowaniu PIN — w profilu)' : 'Guest mode: saved in browser (stored in profile after PIN login)');

    const items = catalog.length ? catalog : [
      { id: 'revelio_signals', title_en: 'Quantitative Daily Signals', title_pl: 'Dzienne sygnały ilościowe', title_de: 'Tägliche Quant-Signale', desc_en: 'ORB 30m, IBS, ATR(20)/Stop, SMA Regime, Options/HEBEL.', desc_pl: 'ORB 30m, IBS, ATR(20)/Stop, Reżim SMA, Opcje/HEBEL.', desc_de: 'ORB 30m, IBS, ATR(20)/Stop, SMA-Regime, Optionen/HEBEL.', source_name: 'Revelio-Trading/ai-trading-contest', source_url: 'https://github.com/Revelio-Trading/ai-trading-contest', license: 'MIT' },
      { id: 'candlestick_ohlc_bak', title_en: 'C++20 Candlestick Patterns & Backtest', title_pl: 'Formacje świecowe C++20 i backtest', title_de: 'C++20-Kerzenmuster & Backtest', desc_en: '35-pattern detector, AccuracyTrials stats, chart markers & /patterns scanner.', desc_pl: 'Wykrywacz 35 formacji, skuteczność AccuracyTrials, znaczniki i skaner /patterns.', desc_de: '35-Muster-Detektor, Trefferquoten, Chart-Marker & /patterns-Scanner.', source_name: 'przemyslawbak/OHLC_Candlestick_Patterns', source_url: 'https://github.com/przemyslawbak/OHLC_Candlestick_Patterns', license: 'MIT' },
      { id: 'motivewave_trend', title_en: 'Dual-MA Trend-Context Filtering', title_pl: 'Filtrowanie trendu (EMA/SMA)', title_de: 'Dual-MA-Trendkontext-Filter', desc_en: 'EMA 20/50 & SMA 50/200 context badges, trend bonus & cohort.', desc_pl: 'Odznaki EMA 20/50 i SMA 50/200, premia trendu oraz kohorta w backteście.', desc_de: 'EMA 20/50 & SMA 50/200 Badges, Trend-Bonus & Kohorte.', source_name: 'RauchenwaldC/motivewave-candlestick-pattern-study', source_url: 'https://github.com/RauchenwaldC/motivewave-candlestick-pattern-study', license: 'MIT' },
      { id: 'zigzag_fibonacci', title_en: 'C++20 ZigZag & Fibonacci Formations', title_pl: 'ZigZag C++20 i formacje Fibonacciego', title_de: 'C++20-ZigZag & Fibonacci-Formationen', desc_en: 'Classic (Double Top/Bottom, H&S, Triangles) & Harmonic (AB=CD, Gartley, Bat) pivot formations with chart overlay.', desc_pl: 'Formacje klasyczne (podwójny szczyt/dno, RGR, trójkąty) i harmoniczne (AB=CD, Gartley, Bat) z linią na wykresie.', desc_de: 'Klassische & harmonische Fibonacci-Formation (AB=CD, Gartley, Bat) mit Chart-Overlay.', source_name: 'przemyslawbak/OHLC_Candlestick_Patterns', source_url: 'https://github.com/przemyslawbak/OHLC_Candlestick_Patterns', license: 'MIT' },
    ];
    const list = dlg.querySelector('#smt-mod-list');
    list.innerHTML = items.map(m => {
      const checked = !!state[m.id];
      const title = L === 'pl' ? m.title_pl : (L === 'de' ? m.title_de : m.title_en);
      const desc = L === 'pl' ? m.desc_pl : (L === 'de' ? m.desc_de : m.desc_en);
      return `
        <label style="display:flex;gap:12px;align-items:flex-start;background:#f4ecdc;border:1px solid ${checked ? '#2f7d42' : '#d7cbb4'};border-radius:10px;padding:10px 12px;cursor:pointer">
          <input type="checkbox" data-mod-id="${esc(m.id)}" ${checked ? 'checked' : ''} style="margin-top:3px;width:17px;height:17px;accent-color:#2f7d42;cursor:pointer">
          <span style="flex:1">
            <span style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-weight:800;font-size:.86rem">
              <span>${esc(title)}</span>
              <span style="font-size:.66rem;padding:1px 6px;border-radius:999px;background:#e5dcc8;color:#3f3528">${esc(m.license || 'MIT')}</span>
            </span>
            <span style="display:block;font-size:.77rem;color:#524637;margin-top:2px;line-height:1.4">${esc(desc)}</span>
            <span style="display:block;font-size:.71rem;color:#746753;margin-top:4px">
              ${L === 'pl' ? 'Źródło inspiracji:' : (L === 'de' ? 'Inspiriert von:' : 'Inspired by:')}
              <a href="${esc(m.source_url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()" style="color:#8f5e00;font-weight:700">${esc(m.source_name)}</a>
            </span>
          </span>
        </label>`;
    }).join('');
    list.querySelectorAll('input[data-mod-id]').forEach(inp => {
      inp.onchange = () => setEnabled({ [inp.dataset.modId]: inp.checked });
    });
  }

  function openModal() {
    const dlg = ensureModal();
    renderModalBody();
    if (!dlg.open) dlg.showModal();
  }

  window.SMT_MODULES = {
    isEnabled: (id) => !!state[id],
    getState: () => ({ ...state }),
    getCatalog: () => catalog.slice(),
    isLoaded: () => loaded,
    setEnabled,
    openModal,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
