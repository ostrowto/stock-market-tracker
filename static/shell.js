(function () {
  let allLogs = [];
  let logFilter = 'ALL';
  let logSearch = '';
  let paused = false;
  let nextCycleMs = null;
  let lastLogIdSeen = null;
  let drawerOpen = false;

  function t(k, fb) { return window.SMT_I18N ? window.SMT_I18N.t(k, fb) : (fb || k); }
  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function fmtTime(iso) {
    if (!iso) return '--:--:--';
    try { return new Date(iso).toLocaleTimeString(window.SMT_I18N.getLocale(), { hour12: false }); }
    catch (e) { return iso.slice(11, 19); }
  }

  function renderDrawerLogs() {
    const body = document.getElementById('smt-drawer-body');
    if (!body) return;
    const q = logSearch.trim().toLowerCase();
    const rows = allLogs.filter(r => {
      if (logFilter === 'OK' && r.status !== 'OK') return false;
      if (logFilter === 'ERROR' && r.status !== 'ERROR') return false;
      if (logFilter === 'PHONE' && !(String(r.source).toLowerCase().includes('phone') || String(r.description).toLowerCase().includes('phone') || String(r.description).toLowerCase().includes('stockclockone'))) return false;
      if (logFilter === 'PATTERNS' && String(r.source).toUpperCase() !== 'PATTERNS') return false;
      if (q && !(String(r.source).toLowerCase().includes(q) || String(r.description).toLowerCase().includes(q))) return false;
      return true;
    });
    if (!rows.length) {
      body.innerHTML = `<div style="color:#9c8f79;padding:12px 0">No matching log events.</div>`;
      return;
    }
    body.innerHTML = rows.map(r => `
      <div class="smt-log-row">
        <span class="lt">${esc(fmtTime(r.occurred_at))}</span>
        <span class="ls" title="${esc(r.source)}">${esc(r.source)}</span>
        <span class="ld">${esc(r.description)}</span>
        <span class="st ${esc(r.status)}">${esc(r.status)}</span>
      </div>`).join('');
  }

  function flashBar() {
    const bar = document.getElementById('smt-livebar');
    if (!bar) return;
    bar.classList.add('flash');
    setTimeout(() => bar.classList.remove('flash'), 650);
  }

  async function pollTelemetry() {
    try {
      const [st, logs] = await Promise.all([
        fetch('/api/status').then(r => r.json()),
        fetch('/api/logs?limit=80').then(r => r.json()),
      ]);

      const bar = document.getElementById('smt-livebar');
      const led = document.getElementById('smt-led');
      const stateChip = document.getElementById('smt-state-chip');
      const cycleChip = document.getElementById('smt-cycle-chip');
      const phoneChip = document.getElementById('smt-phone-chip');
      const ticker = document.getElementById('smt-ticker-msg');
      const rbtn = document.getElementById('smt-refresh-btn');

      const state = st.state || 'idle';
      if (bar) bar.classList.toggle('collecting', state === 'collecting');
      if (rbtn) rbtn.classList.toggle('spinning', state === 'collecting');
      if (led) led.className = 'smt-led ' + (state === 'collecting' ? 'collecting' : state === 'error' ? 'error' : 'ready');
      if (stateChip) {
        stateChip.textContent = state === 'collecting' ? t('live_fetching') : state === 'error' ? t('live_error') : t('live_alive');
        stateChip.className = 'smt-chip ' + (state === 'error' ? '' : 'live');
      }
      if (cycleChip) cycleChip.textContent = `${t('live_cycle')} #${st.cycle_count || 0}`;
      if (phoneChip) {
        const ic = st.ingest_count || 0;
        phoneChip.style.display = ic > 0 ? 'inline-block' : 'none';
        phoneChip.textContent = `📱 ${t('live_phone')}: ${ic}`;
      }
      nextCycleMs = st.next_cycle_at ? new Date(st.next_cycle_at).getTime() : null;

      if (Array.isArray(logs) && logs.length) {
        const newestId = logs[0].id;
        if (lastLogIdSeen !== null && newestId !== lastLogIdSeen) {
          flashBar();
        }
        lastLogIdSeen = newestId;
        if (!paused) {
          allLogs = logs;
          renderDrawerLogs();
        }
        const top = logs[0];
        if (ticker) {
          ticker.className = 'smt-ticker-msg ' + (top.status === 'ERROR' ? 'is-err' : 'is-ok');
          ticker.innerHTML = `<span class="ts">[${esc(fmtTime(top.occurred_at))}]</span><span class="src">${esc(top.source)}</span>${esc(top.description)}`;
        }
      } else if (ticker) {
        ticker.textContent = t('live_waiting');
      }
    } catch (e) {
      const led = document.getElementById('smt-led');
      const stateChip = document.getElementById('smt-state-chip');
      if (led) led.className = 'smt-led error';
      if (stateChip) stateChip.textContent = 'OFFLINE';
    }
  }

  function tickCountdown() {
    const el = document.getElementById('smt-cd-chip');
    if (!el) return;
    if (!nextCycleMs) { el.textContent = '--s'; return; }
    const s = Math.max(0, Math.round((nextCycleMs - Date.now()) / 1000));
    el.textContent = `${t('live_next')} ${s}s`;
  }

  window.SMT_SHELL = {
    toggleDrawer() {
      drawerOpen = !drawerOpen;
      const d = document.getElementById('smt-drawer');
      const btn = document.getElementById('smt-logs-btn');
      if (d) d.classList.toggle('open', drawerOpen);
      if (btn) btn.textContent = drawerOpen ? `⌃ ${t('btn_hide')}` : `⌄ ${t('btn_logs')}`;
    },
    setLogFilter(f, btnEl) {
      logFilter = f;
      document.querySelectorAll('.smt-fbtn').forEach(b => b.classList.remove('active'));
      if (btnEl) btnEl.classList.add('active');
      renderDrawerLogs();
    },
    setLogSearch(val) {
      logSearch = val || '';
      renderDrawerLogs();
    },
    togglePause() {
      paused = !paused;
      const btn = document.getElementById('smt-pause-btn');
      if (btn) btn.textContent = paused ? t('resume_scroll') : t('pause_scroll');
      if (!paused) pollTelemetry();
    },
    async triggerRefresh() {
      const btn = document.getElementById('smt-refresh-btn');
      if (btn) btn.classList.add('spinning');
      try {
        await fetch('/api/refresh', { method: 'POST' });
        flashBar();
        setTimeout(pollTelemetry, 900);
        window.dispatchEvent(new CustomEvent('smt:refresh'));
      } finally {
        setTimeout(() => btn && btn.classList.remove('spinning'), 1100);
      }
    },
    openHelp(title, body) {
      let dlg = document.getElementById('smt-global-help');
      if (!dlg) {
        dlg = document.createElement('dialog');
        dlg.id = 'smt-global-help';
        dlg.className = 'smt-modal';
        dlg.innerHTML = `<h4 id="smt-gh-title"></h4><p id="smt-gh-body"></p><button class="btn primary" type="button" onclick="this.closest('dialog').close()">${esc(t('btn_close'))}</button>`;
        document.body.appendChild(dlg);
      }
      dlg.querySelector('#smt-gh-title').textContent = title;
      dlg.querySelector('#smt-gh-body').textContent = body;
      dlg.querySelector('button').textContent = t('btn_close');
      dlg.showModal();
    },
    showHelpKey(key) {
      this.openHelp(t(`help_${key}_t`), t(`help_${key}_b`));
    },
    refreshNow: pollTelemetry
  };

  const FOOTER_TXT = {
    en: {
      note: '<strong>Educational Purposes Only:</strong> Stock Market Tracker is a research &amp; learning tool — calculations, projections, and signals may contain errors and are <strong>not</strong> financial advice. Quotes depend on publicly accessible third-party portals and remain subject to their respective terms of use.',
      terms: 'Terms &amp; Disclaimer',
      sources: 'Provider Terms &amp; Sources',
      guide: 'Guide',
    },
    pl: {
      note: '<strong>Wyłącznie do celów edukacyjnych:</strong> Stock Market Tracker jest narzędziem badawczo-edukacyjnym — obliczenia, projekcje i sygnały mogą się mylić i <strong>nie</strong> stanowią porady inwestycyjnej. Dane zależą od publicznie dostępnych portali zewnętrznych i podlegają ich warunkom użytkowania.',
      terms: 'Warunki i zastrzeżenia',
      sources: 'Warunki dostawców danych',
      guide: 'Poradnik',
    },
    de: {
      note: '<strong>Nur zu Bildungszwecken:</strong> Stock Market Tracker ist ein Lern- und Analyseprojekt — Berechnungen, Prognosen und Signale können Fehler enthalten und stellen <strong>keine</strong> Anlageberatung dar. Daten hängen von öffentlich zugänglichen Drittportalen und deren Nutzungsbedingungen ab.',
      terms: 'Bedingungen &amp; Hinweis',
      sources: 'Anbieterbedingungen &amp; Quellen',
      guide: 'Handbuch',
    },
  };

  function renderFooter() {
    let ft = document.getElementById('smt-footer');
    if (!ft) {
      ft = document.createElement('footer');
      ft.id = 'smt-footer';
      ft.className = 'smt-footer';
      document.body.appendChild(ft);
    }
    const lang = window.SMT_I18N ? window.SMT_I18N.getLang() : 'en';
    const f = FOOTER_TXT[lang] || FOOTER_TXT.en;
    ft.innerHTML = `
      <div class="smt-footer-text">⚠️ ${f.note}</div>
      <div class="smt-footer-links">
        <a href="/legal">${f.terms}</a>
        <span>·</span>
        <a href="/legal#sources">${f.sources}</a>
        <span>·</span>
        <a href="/guide">${f.guide}</a>
      </div>`;
  }

  document.addEventListener('DOMContentLoaded', () => {
    if (window.SMT_I18N) window.SMT_I18N.applyDom();
    renderFooter();
    window.addEventListener('smt:lang', renderFooter);
    pollTelemetry();
    setInterval(pollTelemetry, 4000);
    setInterval(tickCountdown, 1000);
  });
})();
