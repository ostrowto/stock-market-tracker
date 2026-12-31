(function () {
  let allLogs = [];
  let logFilter = 'ALL';
  let logSearch = '';
  let paused = false;
  let nextCycleMs = null;
  let lastLogIdSeen = null;
  let drawerOpen = false;
  let flowDrawerOpen = localStorage.getItem('smt_flow_drawer_open') === '1';
  let lastStatus = null;
  let lastDiag = null;
  let diagRunning = false;

  const SRC_NAMES = { orange_pi: 'Orange Pi', pc: 'Komputer', phone: 'Telefon' };

  function t(k, fb) { return window.SMT_I18N ? window.SMT_I18N.t(k, fb) : (fb || k); }
  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function fmtTime(iso) {
    if (!iso) return '--:--:--';
    try { return new Date(iso).toLocaleTimeString(window.SMT_I18N.getLocale(), { hour12: false }); }
    catch (e) { return iso.slice(11, 19); }
  }
  function fmtDateTime(iso) {
    if (!iso) return '—';
    try { return new Date(iso).toLocaleString('pl-PL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }); }
    catch (e) { return iso.slice(0, 16).replace('T', ' '); }
  }
  function fmtNum(v) {
    const n = Number(v);
    return Number.isFinite(n) ? n.toLocaleString('pl-PL') : '—';
  }
  function fmtBat(p) {
    if (!p || p.battery_pct === null || p.battery_pct === undefined) return '';
    const chg = p.is_charging ? '⚡' : '';
    const tmp = (p.battery_temp_c !== null && p.battery_temp_c !== undefined) ? ` ${Number(p.battery_temp_c).toFixed(1)}°C` : '';
    return `🔋${p.battery_pct}%${chg}${tmp}`;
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

  function renderFlowDrawer(st) {
    if (!st) return;
    const activeSource = st.active_source || (st.phone_active ? 'phone' : (st.collector_node || 'pc'));
    const collectorNode = st.collector_node || 'pc';
    const mode = st.energy_mode || (st.phone_active ? 'phone_feeding' : 'server_pull');
    const phones = Array.isArray(st.connected_phones) ? st.connected_phones : [];
    const syno = st.synology_backup || {};
    const today = st.today_stats || {};
    const storage = st.storage || {};

    // Mode pill + sync summary
    const modeEl = document.getElementById('sf-mode-badge');
    if (modeEl) {
      if (mode === 'phone_feeding') {
        modeEl.className = 'smt-flow-mode ok';
        modeEl.textContent = collectorNode === 'orange_pi'
          ? '📱 Telefon zasila · 🍊 Orange Pi pośredniczy (węzeł)'
          : '📱 Telefon zasila · serwer pośredniczy';
      } else if (mode === 'standby') {
        modeEl.className = 'smt-flow-mode warn';
        modeEl.textContent = collectorNode === 'orange_pi'
          ? `⇄ Węzeł pośredniczy · zbiera ${SRC_NAMES[activeSource] || activeSource}`
          : `⏸ Pośredniczy · zbiera ${SRC_NAMES[activeSource] || activeSource}`;
      } else if (mode === 'hybrid') {
        modeEl.className = 'smt-flow-mode warn';
        modeEl.textContent = '⇄ Hybryda · Telefon + węzeł API';
      } else {
        modeEl.className = 'smt-flow-mode ok';
        modeEl.textContent = activeSource === 'orange_pi' ? '🍊 Orange Pi: zbiera API + węzeł' : '💻 Komputer pobiera API';
      }
    }
    const opiTempVal = (st.cpu_temp_c !== null && st.cpu_temp_c !== undefined) ? Number(st.cpu_temp_c) : null;
    const opiTempCls = opiTempVal == null ? '' : (opiTempVal >= 67 ? 'sf-temp-hot' : (opiTempVal >= 60 ? 'sf-temp-warn' : 'sf-temp-ok'));
    const syncEl = document.getElementById('sf-sync-text');
    if (syncEl) {
      const parts = [];
      if (opiTempVal !== null) {
        parts.push(`<span class="sf-temp-badge ${opiTempCls}">🌡️ OPI CPU: ${opiTempVal.toFixed(1)}°C</span>`);
      }
      if (st.last_sync_info && st.last_sync_info.summary) parts.push(`🔄 ${esc(st.last_sync_info.summary)}`);
      syncEl.innerHTML = parts.join(' · ');
    }

    // 3-way interactive source switch buttons
    ['orange_pi', 'pc', 'phone'].forEach(k => {
      const b = document.getElementById(`sf-sw-${k}`);
      if (!b) return;
      b.classList.remove('active', 'opi', 'pc', 'phone', 'relay');
      if (activeSource === k) {
        b.classList.add('active', k === 'orange_pi' ? 'opi' : k);
      } else if (k === 'orange_pi' && collectorNode === 'orange_pi') {
        b.classList.add('relay');
      }
    });
    const opiSub = document.getElementById('sf-sw-opi-sub');
    if (opiSub) {
      const tmp = (collectorNode === 'orange_pi' && opiTempVal != null) ? `${opiTempVal.toFixed(0)}°C` : '24/7';
      opiSub.textContent = activeSource === 'orange_pi'
        ? `ONLINE · ZBIERA · ${tmp}`
        : (collectorNode === 'orange_pi' ? `ONLINE · WĘZEŁ · ${tmp}` : '24/7 · LAN');
    }
    const pcSub = document.getElementById('sf-sw-pc-sub');
    if (pcSub) {
      pcSub.textContent = activeSource === 'pc' ? 'AKTYWNE' : 'Przełącz na PC';
    }
    const phSub = document.getElementById('sf-sw-phone-sub');
    if (phSub) {
      if (phones.length) {
        const p0 = phones[0];
        const bt = fmtBat(p0);
        phSub.textContent = bt ? bt : `${p0.collecting ? 'wysyła' : 'online'}`;
      } else {
        phSub.textContent = 'Brak połączenia';
      }
    }

    // Node & Phone dual-status chips (power/online + process role)
    const pStrip = document.getElementById('sf-phone-strip');
    if (pStrip) {
      const chips = [];
      if (collectorNode === 'orange_pi') {
        const roleTxt = activeSource === 'orange_pi'
          ? 'zbiera API + węzeł'
          : (activeSource === 'phone' ? 'pośredniczy (węzeł · DB · backup)' : 'węzeł DB / backup');
        const chipCls = opiTempVal != null && opiTempVal >= 67 ? 'sf-phone-chip hot' : 'sf-phone-chip relay';
        const tTxt = opiTempVal != null ? ` · ${opiTempVal.toFixed(1)}°C` : '';
        chips.push(`<span class="${chipCls}" title="Orange Pi jest włączony 24/7 i pośredniczy w wymianie danych między telefonem, MariaDB i Synology">🍊 Orange Pi · 🟢 włączony · ${roleTxt}${tTxt}</span>`);
      }
      if (phones.length) {
        phones.forEach(p => {
          const hot = p.battery_temp_c != null && Number(p.battery_temp_c) >= 40;
          const cls = hot ? 'sf-phone-chip hot' : (p.collecting ? 'sf-phone-chip ok' : 'sf-phone-chip');
          const bt = fmtBat(p);
          chips.push(`<span class="${cls}" title="Wersja v${esc(p.app_version || '?')} · ${esc(p.ip || 'LAN')}">📱 ${esc(p.device_name || 'Telefon')} · 🟢 włączony ${bt ? '· ' + esc(bt) : ''} · ${p.collecting ? 'zbiera ✓' : 'gotowy'}</span>`);
        });
      } else {
        chips.push(`<span style="opacity:.78">Brak aktywnego telefonu — użyj przycisku QR poniżej, aby połączyć.</span>`);
      }
      pStrip.innerHTML = chips.join('');
    }

    // MariaDB block
    const dbMain = document.getElementById('sf-db-main');
    const dbSub = document.getElementById('sf-db-sub');
    const candlesToday = today.candles_today != null ? today.candles_today : today.total_today;
    if (dbMain) {
      dbMain.textContent = candlesToday != null ? `+${fmtNum(candlesToday)} świec dziś` : `${st.active_instruments || 0} sym aktywnych`;
    }
    if (dbSub) {
      const tel = today.from_phone_today != null ? `Tel: ${fmtNum(today.from_phone_today)} · API: ${fmtNum(today.from_pull_today || 0)}` : `Cykl #${st.cycle_count || 0}`;
      const free = storage.disk_free_gb != null ? ` · ${Number(storage.disk_free_gb).toFixed(0)} GB wolne` : '';
      dbSub.textContent = tel + free;
    }

    // Synology block
    const synoCard = document.getElementById('sf-syno-card');
    const synoMain = document.getElementById('sf-syno-main');
    const synoSub = document.getElementById('sf-syno-sub');
    const sst = syno.state || 'unconfigured';
    const sCls = sst === 'ok' ? 'ok' : (sst === 'error' ? 'err' : 'warn');
    if (synoCard) synoCard.className = `sf-block sf-block-syno ${sCls}`;
    if (synoMain) {
      if (sst === 'ok' && syno.last_ok_at) {
        const hhmm = new Date(syno.last_ok_at).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit' });
        synoMain.textContent = `✅ OK · ${hhmm}`;
      } else if (sst === 'error') {
        synoMain.textContent = '❌ Błąd kopii';
      } else if (sst === 'warn') {
        synoMain.textContent = `🟠 Opóźniona`;
      } else {
        synoMain.textContent = '🟠 Czeka na SMB';
      }
    }
    if (synoSub) {
      synoSub.textContent = syno.size_mb ? `${syno.size_mb} MB · co 1h` : (syno.message ? String(syno.message).slice(0, 38) : 'Kopia godzinna');
    }

    // Bottom today line + dynamic shutdown button
    const tLine = document.getElementById('sf-today-line');
    if (tLine) {
      const tfsObj = today.timeframes_today || today.by_tf;
      const tfParts = tfsObj
        ? ['1m', '5m', '15m', '1h'].filter(k => tfsObj[k] != null).map(k => `${k}: ${tfsObj[k]}`).join(' · ')
        : '';
      const freeTxt = storage.disk_free_gb != null
        ? ` | 💾 ${Number(storage.disk_free_gb).toFixed(0)} GB wolne${storage.runway_label ? ' · ' + storage.runway_label : ''}`
        : '';
      const archTxt = today.candles_total != null ? ` | Archive: <strong>${fmtNum(today.candles_total)}</strong>` : '';
      tLine.innerHTML = `🗄️ <strong>Dziś w bazie:</strong> +${fmtNum(candlesToday || 0)} świec${tfParts ? ` (${esc(tfParts)})` : ''} | Tel: <strong>${fmtNum(today.from_phone_today || 0)}</strong> · API: <strong>${fmtNum(today.from_pull_today || 0)}</strong>${archTxt}${esc(freeTxt)}`;
    }
    const sdBtn = document.getElementById('sf-shutdown-btn');
    if (sdBtn) {
      const hTarget = st.handover_target || (st.orange_pi_url ? 'orange_pi' : 'local');
      const hLabel = st.handover_target_label || (hTarget === 'phone' ? 'Telefon' : 'Orange Pi');
      sdBtn.dataset.target = hTarget;
      sdBtn.dataset.label = hLabel;
      sdBtn.textContent = hTarget === 'local' ? '⏻ Zamknij serwer laptopa' : `⏻ Zakończ pracę → ${hLabel}`;
      sdBtn.style.display = (collectorNode === 'pc' && (st.orange_pi_url || hTarget === 'phone')) ? '' : 'none';
    }
  }

  function renderDiagSummary(run) {
    lastDiag = run || null;
    const badge = document.getElementById('sf-diag-badge');
    const card = document.getElementById('sf-diag-card');
    const main = document.getElementById('sf-diag-main');
    const sub = document.getElementById('sf-diag-sub');
    if (!run) {
      if (badge) { badge.className = 'sf-btn pill'; badge.textContent = 'Raport: brak'; }
      if (card) card.className = 'sf-block sf-block-diag';
      if (main) main.textContent = 'Brak testu';
      if (sub) sub.textContent = 'Kliknij „Sprawdź stan”';
      return;
    }
    const st = String(run.overall_status || 'OK').toUpperCase();
    const cls = st === 'ERROR' ? 'err' : (st === 'WARN' ? 'warn' : 'ok');
    const icon = st === 'ERROR' ? '❌' : (st === 'WARN' ? '🟠' : '✅');
    if (badge) {
      badge.className = `sf-btn pill ${cls}`;
      badge.textContent = `${icon} ${st} · ${fmtDateTime(run.ran_at)}`;
    }
    if (card) card.className = `sf-block sf-block-diag ${cls}`;
    if (main) main.textContent = `${icon} ${st} · ${fmtDateTime(run.ran_at)}`;
    const notes = (run.diff && Array.isArray(run.diff.notes) && run.diff.notes[0]) ? run.diff.notes[0] : (run.summary_text || '');
    if (sub) sub.textContent = notes.slice(0, 56);
  }

  async function loadLatestDiag() {
    try {
      const d = await fetch('/api/diagnostics/latest').then(r => r.json());
      if (d && d.ok) renderDiagSummary(d.run);
    } catch (e) {}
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
      lastStatus = st;
      renderFlowDrawer(st);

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
        const p0 = Array.isArray(st.connected_phones) && st.connected_phones[0];
        const bt = p0 && p0.battery_pct != null ? ` · ${p0.battery_pct}%${p0.is_charging ? '⚡' : ''}` : '';
        phoneChip.style.display = (ic > 0 || p0) ? 'inline-block' : 'none';
        phoneChip.textContent = `📱 ${t('live_phone')}: ${ic}${bt}`;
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

  function applyFlowDrawerState() {
    const fd = document.getElementById('smt-flow-drawer');
    const fb = document.getElementById('smt-flow-btn');
    if (fd) fd.classList.toggle('open', flowDrawerOpen);
    if (fb) fb.classList.toggle('active', flowDrawerOpen);
  }

  function ensureDiagModal() {
    let dlg = document.getElementById('smt-diag-modal');
    if (!dlg) {
      dlg = document.createElement('dialog');
      dlg.id = 'smt-diag-modal';
      dlg.className = 'smt-diag-modal';
      dlg.innerHTML = `
        <div class="sdm-head">
          <h3 id="sdm-title">🩺 Raport diagnostyczny systemu</h3>
          <button type="button" class="sf-btn" onclick="document.getElementById('smt-diag-modal').close()">✕ Zamknij</button>
        </div>
        <div class="sdm-body" id="sdm-body">Ładowanie…</div>
        <div class="sdm-foot">
          <button type="button" class="sf-btn diag" id="sdm-rerun-btn" onclick="SMT_SHELL.runDiagnostics(true)">🔄 Uruchom ponownie</button>
          <button type="button" class="sf-btn" onclick="document.getElementById('smt-diag-modal').close()">Zamknij</button>
        </div>`;
      dlg.addEventListener('click', ev => { if (ev.target === dlg) dlg.close(); });
      document.body.appendChild(dlg);
    }
    return dlg;
  }

  function renderDiagModalContent(run, history) {
    const body = document.getElementById('sdm-body');
    const title = document.getElementById('sdm-title');
    if (!body) return;
    if (!run) {
      body.innerHTML = `<div class="sdm-sec">Brak zapisanych testów diagnostycznych. Kliknij <strong>Uruchom ponownie</strong>, aby wykonać pierwszy skan i zapisać punkt bazowy w bazie MariaDB.</div>`;
      return;
    }
    const snap = run.snapshot || {};
    const db = snap.db || {};
    const btc = snap.btc || {};
    const syno = snap.synology || {};
    const opi = snap.orange_pi || {};
    const phones = Array.isArray(snap.phones) ? snap.phones : [];
    const inc = snap.incidents || {};
    const con = snap.consistency || null;
    const diff = run.diff || {};
    const st = String(run.overall_status || 'OK').toUpperCase();
    if (title) {
      title.innerHTML = `🩺 Raport diagnostyczny <span class="sdm-badge ${esc(st)}">${esc(st)}</span> · ${esc(fmtDateTime(run.ran_at))}`;
    }

    const phoneHtml = phones.length
      ? phones.map(p => `<li><strong>${esc(p.device_name || 'Telefon')}</strong> (${esc(p.ip || 'LAN')}, v${esc(p.app_version || '?')}) — ${p.collecting ? 'zbiera ✓' : 'czuwa'} ${fmtBat(p) ? '· ' + esc(fmtBat(p)) : ''}${p.power_source ? ' (' + esc(p.power_source) + ')' : ''}</li>`).join('')
      : '<li>Brak aktywnie podłączonego telefonu.</li>';

    const diffNotes = Array.isArray(diff.notes) && diff.notes.length
      ? diff.notes.map(n => `<li>${esc(n)}</li>`).join('')
      : '<li>Brak istotnych zmian od ostatniego testu.</li>';

    const warnErrList = [
      ...(Array.isArray(inc.errors) ? inc.errors.map(e => `<li style="color:#a1261c"><strong>BŁĄD:</strong> ${esc(e)}</li>`) : []),
      ...(Array.isArray(inc.warnings) ? inc.warnings.map(w => `<li style="color:#8a5d07"><strong>UWAGA:</strong> ${esc(w)}</li>`) : []),
    ].join('');

    const groupsHtml = Array.isArray(inc.top_groups) && inc.top_groups.length
      ? `<table class="sdm-table"><thead><tr><th>Źródło</th><th>Komunikat</th><th style="text-align:right">Liczba (24h)</th></tr></thead><tbody>` +
        inc.top_groups.map(g => `<tr><td><strong>${esc(g.source)}</strong></td><td>${esc(g.message)}</td><td style="text-align:right"><strong>${g.count}</strong></td></tr>`).join('') +
        `</tbody></table>`
      : `<div style="color:#16522e;font-weight:700">Brak błędów w logach z ostatnich 24h ✓</div>`;

    let consistencyHtml = '';
    if (con) {
      const ohlcBad = (con.ohlc && con.ohlc.anomalies_24h) || 0;
      const gInfo = con.gaps_1m_crypto || {};
      const gCount = gInfo.count_24h || 0;
      const gMax = gInfo.max_gap_min || 0;
      const topGap = (Array.isArray(gInfo.top_gaps) && gInfo.top_gaps[0]) || null;
      const roll = con.rollup || {};
      const emptyTiles = Array.isArray(con.empty_visible_tiles) ? con.empty_visible_tiles : [];
      const pwr = con.power || {};
      const drifts = Array.isArray(con.phone_drifts) ? con.phone_drifts : [];
      consistencyHtml = `
      <div class="sdm-sec">
        <h4>🧪 Spójność świec i stanów między węzłami</h4>
        <table class="sdm-table">
          <tbody>
            <tr><td><strong>Anomalie OHLC (24h)</strong></td><td>${ohlcBad === 0 ? '<span style="color:#16522e;font-weight:700">0 ✓</span>' : `<span style="color:#a1261c;font-weight:700">${ohlcBad} błędów</span>`}</td></tr>
            <tr><td><strong>Luki 1m (krypto 24/7, 24h)</strong></td><td>${gCount === 0 ? '<span style="color:#16522e;font-weight:700">0 ✓</span>' : `${gCount} luk (max <strong>${esc(gMax)} min</strong>${topGap ? `, ${esc(topGap.symbol)} ${esc(topGap.from_pl)}→${esc(topGap.to_pl)}` : ''})`}</td></tr>
            <tr><td><strong>Rollup BTC 1m→5m/15m/1h</strong></td><td>${roll.ok !== false ? '<span style="color:#16522e;font-weight:700">Spójny ✓</span>' : `<span style="color:#8a5d07;font-weight:700">${esc((roll.stale || []).join(', '))}</span>`}</td></tr>
            <tr><td><strong>Puste kafelki (/home)</strong></td><td>${emptyTiles.length === 0 ? '<span style="color:#16522e;font-weight:700">0 ✓</span>' : `<span style="color:#8a5d07;font-weight:700">${esc(emptyTiles.join(', '))}</span>`}</td></tr>
            <tr><td><strong>Awarie zasilania (24h / razem)</strong></td><td>${(pwr.outages_24h || 0) === 0 ? `<span style="color:#16522e;font-weight:700">0 / ${pwr.outages_total || 0} ✓</span>` : `<span style="color:#8a5d07;font-weight:700">${pwr.outages_24h} / ${pwr.outages_total || pwr.outages_24h}</span>`}${pwr.heartbeat_age_sec != null ? ` · heartbeat ${pwr.heartbeat_age_sec}s` : ''}</td></tr>
            <tr><td><strong>Zgodność listy DB ↔ Telefon</strong></td><td>${drifts.length === 0 ? '<span style="color:#16522e;font-weight:700">OK ✓</span>' : drifts.map(d => `<span style="color:#8a5d07;font-weight:700">${esc(d.device_name)}: ${d.phone_count} vs DB ${d.db_count}</span>`).join(', ')}</td></tr>
          </tbody>
        </table>
      </div>`;
    }

    const histHtml = Array.isArray(history) && history.length
      ? `<table class="sdm-table"><thead><tr><th>Data</th><th>Tryb</th><th>Status</th><th>Podsumowanie</th></tr></thead><tbody>` +
        history.map(h => `<tr><td>${esc(fmtDateTime(h.ran_at))}</td><td>${esc(h.trigger_type)}</td><td><span class="sdm-badge ${esc(h.overall_status)}">${esc(h.overall_status)}</span></td><td>${esc(h.summary_text)}</td></tr>`).join('') +
        `</tbody></table>`
      : '';

    const dirStats = syno.hourly_dir_stats;
    const dirInfo = dirStats && dirStats.count != null
      ? `${dirStats.count} plików · ${dirStats.total_mb} MB`
      : (syno.size_mb ? `${syno.size_mb} MB` : '—');

    body.innerHTML = `
      <div class="sdm-grid">
        <div class="sdm-kpi">
          <div class="k">MariaDB</div>
          <div class="v">${fmtNum(db.total_candles || 0)} świec</div>
          <div class="s">Rozmiar: ${db.size_mb || 0} MB · Wolne: ${db.disk_free_gb ?? '—'} GB</div>
        </div>
        <div class="sdm-kpi">
          <div class="k">BTC-USD (1m · 24/7)</div>
          <div class="v">${btc.latest_price != null ? fmtNum(btc.latest_price) + ' USD' : '—'}</div>
          <div class="s">12h: ${btc.last_12h_1m ?? 0} świec · wiek: ${btc.age_seconds != null ? Math.floor(btc.age_seconds / 60) + ' min' : '—'}</div>
        </div>
        <div class="sdm-kpi">
          <div class="k">Synology DS213j</div>
          <div class="v">${syno.ok ? '✅ OK' : esc(syno.state || '—')}</div>
          <div class="s">${esc(dirInfo)}${syno.last_ok_at ? ' · ' + fmtTime(syno.last_ok_at) : ''}</div>
        </div>
        <div class="sdm-kpi">
          <div class="k">Orange Pi Zero 3</div>
          <div class="v">${opi.cpu_temp_c != null ? Number(opi.cpu_temp_c).toFixed(1) + ' °C' : (opi.reachable ? 'Online' : 'Offline')}</div>
          <div class="s">${opi.ram_used_mb != null ? `RAM: ${opi.ram_used_mb}/${opi.ram_total_mb} MB` : `Cykl #${opi.cycle_count ?? '—'}`}${opi.uptime_hours != null ? ` · up ${opi.uptime_hours}h` : ''}</div>
        </div>
      </div>

      <div class="sdm-sec">
        <h4>📈 Zmiany od ostatniego testu${diff.previous_ran_at ? ' (' + esc(fmtDateTime(diff.previous_ran_at)) + ')' : ''}</h4>
        <ul class="sdm-list">${diffNotes}</ul>
      </div>

      ${consistencyHtml}

      ${warnErrList ? `<div class="sdm-sec"><h4>⚠️ Wykryte uwagi / błędy</h4><ul class="sdm-list">${warnErrList}</ul></div>` : ''}

      <div class="sdm-sec">
        <h4>📱 Telefon(y) Stock Clock One &amp; synchronizacja</h4>
        <ul class="sdm-list">
          ${phoneHtml}
          ${snap.instruments && snap.instruments.sync_summary ? `<li>🔄 ${esc(snap.instruments.sync_summary)}</li>` : ''}
        </ul>
      </div>

      <div class="sdm-sec">
        <h4>🧾 Incydenty z ostatnich 24h (łącznie: ${inc.total_errors_24h || 0})</h4>
        ${groupsHtml}
      </div>

      ${histHtml ? `<div class="sdm-sec"><h4>🕒 Historia diagnostyki (ostatnie uruchomienia)</h4>${histHtml}</div>` : ''}
    `;
  }

  function ensureGlobalQrModal() {
    let m = document.getElementById('qr-pair-modal');
    if (m) return m;
    m = document.createElement('div');
    m.id = 'qr-pair-modal';
    m.style.cssText = 'position:fixed;inset:0;background:rgba(20,38,44,.58);display:none;align-items:center;justify-content:center;z-index:9999;padding:16px;';
    m.onclick = ev => { if (ev.target === m) window.SMT_SHELL.closeQrPairModal(); };
    m.innerHTML = `
      <div style="background:#f3fafc;border:2px solid #2b6f7a;border-radius:18px;max-width:410px;width:100%;padding:18px 20px;box-shadow:0 16px 48px rgba(0,0,0,.28);text-align:center;color:#143038">
        <h3 style="margin:0 0 6px;font-size:1.05rem">📷 Połącz Stock Clock One (kod QR)</h3>
        <div style="font-size:.78rem;color:#355d68;margin-bottom:10px">Zeskanuj kod w aplikacji <strong>PC/NAS → Skanuj QR</strong> albo aparatem telefonu.</div>
        <div style="background:#fff;border:1px solid #9bc0ca;border-radius:12px;padding:12px;display:inline-block">
          <img id="qr-pair-img" src="" alt="QR Pair Code" style="width:220px;height:220px;display:block">
        </div>
        <div id="qr-pair-url" style="margin-top:10px;font-family:monospace;font-size:.82rem;font-weight:700;background:#deedf1;padding:6px 10px;border-radius:8px;word-break:break-all">—</div>
        <div style="display:flex;gap:8px;justify-content:center;margin-top:12px">
          <button type="button" class="sf-btn diag" onclick="navigator.clipboard && navigator.clipboard.writeText(document.getElementById('qr-pair-url').textContent)">Kopiuj adres</button>
          <button type="button" class="sf-btn" onclick="SMT_SHELL.closeQrPairModal()">Zamknij</button>
        </div>
      </div>`;
    document.body.appendChild(m);
    return m;
  }

  window.SMT_SHELL = {
    toggleDrawer() {
      drawerOpen = !drawerOpen;
      const d = document.getElementById('smt-drawer');
      const btn = document.getElementById('smt-logs-btn');
      if (d) d.classList.toggle('open', drawerOpen);
      if (btn) btn.textContent = drawerOpen ? `⌃ ${t('btn_hide')}` : `⌄ ${t('btn_logs')}`;
    },
    toggleFlowDrawer() {
      flowDrawerOpen = !flowDrawerOpen;
      localStorage.setItem('smt_flow_drawer_open', flowDrawerOpen ? '1' : '0');
      applyFlowDrawerState();
      if (flowDrawerOpen) {
        if (lastStatus) renderFlowDrawer(lastStatus);
        loadLatestDiag();
      }
    },
    setSourceControlArmed(on) {
      const chk = document.getElementById('sf-arm-chk');
      if (on) {
        const auth = this.getAuth();
        if (!auth.is_master) {
          if (chk) chk.checked = false;
          sourceControlArmed = false;
          applySourceControlArmed();
          this.openLoginModal('Zaloguj się jako Master (#1), aby aktywować sterowanie gromadzeniem danych.');
          return;
        }
      }
      sourceControlArmed = Boolean(on);
      if (chk) chk.checked = sourceControlArmed;
      applySourceControlArmed();
    },
    async switchCollectorSource(target, deviceId, force) {
      if (!sourceControlArmed) {
        return;
      }
      if (typeof window.switchCollectorSource === 'function' && window.location.pathname === '/home') {
        return window.switchCollectorSource(target, deviceId, force);
      }
      try {
        const res = await fetch('/api/ingest/switch', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target, device_id: deviceId || undefined, force: Boolean(force) }),
        });
        const d = await res.json();
        if (!res.ok) {
          if (res.status === 401 && d.login_required && window.SMT_SHELL?.openLoginModal) {
            window.SMT_SHELL.openLoginModal('Zaloguj się jako Master (#1), aby przełączać źródło zbierania (Orange Pi / Komputer / Telefon).');
            return;
          }
          if (d.needs_confirmation && confirm(`${d.error}\n\nCzy mimo to przełączyć?`)) {
            return this.switchCollectorSource(target, deviceId, true);
          }
          alert(d.error || 'Nie udało się przełączyć źródła.');
          return;
        }
        if (d.collector) {
          lastStatus = Object.assign({}, lastStatus || {}, d.collector);
          renderFlowDrawer(lastStatus);
        }
        pollTelemetry();
      } catch (e) {
        alert('Błąd połączenia z serwerem.');
      }
    },
    async runDiagnostics(keepModalOpen) {
      if (diagRunning) return;
      diagRunning = true;
      const btn = document.getElementById('sf-diag-run-btn');
      const rBtn = document.getElementById('sdm-rerun-btn');
      if (btn) { btn.disabled = true; btn.textContent = '⏳ Diagnozuję…'; }
      if (rBtn) { rBtn.disabled = true; rBtn.textContent = '⏳ Skanuję…'; }
      try {
        const res = await fetch('/api/diagnostics/run', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ trigger_type: 'manual' }),
        });
        const d = await res.json();
        if (!res.ok || !d.ok) {
          alert('Błąd diagnostyki: ' + ((d && d.error) || res.status));
          return;
        }
        renderDiagSummary(d.run);
        if (keepModalOpen || true) {
          await this.openDiagnosticsModal(d.run);
        }
        pollTelemetry();
      } catch (e) {
        alert('Błąd połączenia podczas diagnostyki.');
      } finally {
        diagRunning = false;
        if (btn) { btn.disabled = false; btn.textContent = '🩺 Sprawdź stan'; }
        if (rBtn) { rBtn.disabled = false; rBtn.textContent = '🔄 Uruchom ponownie'; }
      }
    },
    async openDiagnosticsModal(preloadedRun) {
      const dlg = ensureDiagModal();
      if (!dlg.open) dlg.showModal();
      const body = document.getElementById('sdm-body');
      if (body && !preloadedRun) body.textContent = 'Ładowanie raportu…';
      try {
        const [latRes, histRes] = await Promise.all([
          preloadedRun ? Promise.resolve({ run: preloadedRun }) : fetch('/api/diagnostics/latest').then(r => r.json()),
          fetch('/api/diagnostics/history?limit=10').then(r => r.json()),
        ]);
        const run = preloadedRun || (latRes && latRes.run) || null;
        if (run) renderDiagSummary(run);
        renderDiagModalContent(run, (histRes && histRes.runs) || []);
      } catch (e) {
        if (body) body.textContent = 'Nie udało się pobrać raportu diagnostycznego.';
      }
    },
    closeQrPairModal() {
      if (typeof window.closeQrPairModal === 'function') return window.closeQrPairModal();
      const m = document.getElementById('qr-pair-modal');
      if (m) m.style.display = 'none';
    },
    openQrPairModal() {
      if (typeof window.openQrPairModal === 'function') return window.openQrPairModal();
      const m = ensureGlobalQrModal();
      m.style.display = 'flex';
      fetch('/api/pair/info').then(r => r.json()).then(d => {
        const img = document.getElementById('qr-pair-img');
        const urlEl = document.getElementById('qr-pair-url');
        if (urlEl) urlEl.textContent = d.server_url || window.location.origin;
        if (img) img.src = `/api/pair/qr.png?ts=${Date.now()}`;
      }).catch(() => {});
    },
    startPcShutdownProcedure() {
      if (typeof window.startPcShutdownProcedure === 'function') return window.startPcShutdownProcedure();
      window.location.href = '/home';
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
    refreshNow: pollTelemetry,
    refreshDiag: loadLatestDiag,
    getAuth() {
      const wrap = document.querySelector('.smt-topbar-wrap');
      return {
        authenticated: wrap?.dataset.auth === '1',
        is_master: wrap?.dataset.isMaster === '1',
        name: wrap?.dataset.authName || '',
        slot: wrap?.dataset.authSlot ? Number(wrap.dataset.authSlot) : null,
      };
    },
    dismissLoginModal() {
      try { sessionStorage.setItem('smt_login_dismissed', '1'); } catch (e) {}
      const dlg = document.getElementById('smt-login-modal');
      if (dlg && dlg.open) dlg.close();
    },
    async logout() {
      try {
        await fetch('/api/auth/logout', { method: 'POST' });
        try { sessionStorage.setItem('smt_login_dismissed', '1'); } catch (e) {}
        location.reload();
      } catch (e) {
        alert('Błąd wylogowania.');
      }
    },
    openLoginModal(reasonText) {
      let dlg = document.getElementById('smt-login-modal');
      if (!dlg) {
        dlg = document.createElement('dialog');
        dlg.id = 'smt-login-modal';
        dlg.className = 'smt-login-modal';
        dlg.addEventListener('click', ev => {
          if (ev.target === dlg) this.dismissLoginModal();
        });
        document.body.appendChild(dlg);
      }
      const auth = this.getAuth();
      if (auth.authenticated) {
        const cls = auth.is_master ? '' : 'user';
        const roleLabel = auth.is_master
          ? 'Master (Slot #1) — pełna kontrola nad spółkami, Orange Pi i telefonem'
          : `Profil #${auth.slot || '?'} — tryb użytkownika (bez uprawnień Master)`;
        dlg.innerHTML = `
          <div class="slm-head">
            <h3>${auth.is_master ? '🟢 Aktywna sesja Master' : '🟡 Aktywna sesja'}</h3>
            <button type="button" class="slm-close" onclick="document.getElementById('smt-login-modal').close()">✕</button>
          </div>
          <div class="slm-body">
            <div class="slm-session-card ${cls}">
              <strong>${esc(auth.name || ('Slot #' + auth.slot))}</strong><br>
              ${esc(roleLabel)}
            </div>
            <p class="slm-sub">Sesja jest zapamiętana w tej przeglądarce nawet po zamknięciu okna lub restarcie komputera (do 30 dni).</p>
            <div class="slm-actions">
              <a class="slm-btn" href="/investor">Panel inwestora</a>
              <button type="button" class="slm-btn danger" onclick="SMT_SHELL.logout()">Wyloguj</button>
            </div>
          </div>`;
      } else {
        const reasonHtml = reasonText
          ? `<div class="slm-reason">${esc(reasonText)}</div>`
          : '';
        dlg.innerHTML = `
          <div class="slm-head">
            <h3>🔐 Zaloguj się — Master / Profil</h3>
            <button type="button" class="slm-close" onclick="SMT_SHELL.dismissLoginModal()">✕</button>
          </div>
          <form class="slm-body" id="slm-form">
            ${reasonHtml}
            <p class="slm-sub">Jako <strong>Master (#1)</strong> sterujesz spółkami (<code>Show / Collect / Purge</code>), źródłem zbierania (<strong>Orange Pi / Komputer / Telefon</strong>) oraz backupem.</p>
            <div class="slm-field">
              <label for="slm-ident">Nazwa profilu lub e-mail (puste = Master #1)</label>
              <input id="slm-ident" type="text" autocomplete="username" placeholder="np. Master (domyślnie Slot #1)">
            </div>
            <div class="slm-field">
              <label for="slm-pin">PIN</label>
              <input id="slm-pin" type="password" inputmode="numeric" autocomplete="current-password" placeholder="Wpisz PIN" required>
            </div>
            <label class="slm-remember">
              <input id="slm-remember" type="checkbox" checked>
              <span>Zapamiętaj logowanie na <strong>30 dni</strong> na tym komputerze</span>
            </label>
            <div class="slm-err" id="slm-err" style="display:none"></div>
            <div class="slm-actions">
              <button type="submit" class="slm-btn primary" id="slm-submit">Zaloguj</button>
              <button type="button" class="slm-btn" onclick="SMT_SHELL.dismissLoginModal()">Tylko podgląd</button>
            </div>
          </form>`;
        const form = dlg.querySelector('#slm-form');
        form.addEventListener('submit', async (ev) => {
          ev.preventDefault();
          const btn = dlg.querySelector('#slm-submit');
          const errEl = dlg.querySelector('#slm-err');
          const ident = (dlg.querySelector('#slm-ident').value || '').trim();
          const pin = (dlg.querySelector('#slm-pin').value || '').trim();
          const remember = dlg.querySelector('#slm-remember').checked;
          errEl.style.display = 'none';
          btn.disabled = true;
          btn.textContent = 'Loguję…';
          try {
            const payload = { pin, remember };
            if (ident) payload.identifier = ident;
            else payload.slot_no = 1;
            const r = await fetch('/api/auth/login', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload),
            });
            const d = await r.json().catch(() => ({}));
            if (!r.ok) {
              errEl.textContent = d.error || 'Nie udało się zalogować.';
              errEl.style.display = 'block';
              btn.disabled = false;
              btn.textContent = 'Zaloguj';
              return;
            }
            try { sessionStorage.removeItem('smt_login_dismissed'); } catch (e) {}
            location.reload();
          } catch (e) {
            errEl.textContent = 'Błąd połączenia z serwerem.';
            errEl.style.display = 'block';
            btn.disabled = false;
            btn.textContent = 'Zaloguj';
          }
        });
      }
      if (!dlg.open) dlg.showModal();
      setTimeout(() => {
        const pinIn = dlg.querySelector('#slm-pin');
        if (pinIn) pinIn.focus();
      }, 40);
    },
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

  document.addEventListener('click', (ev) => {
    document.querySelectorAll('details.smt-dd[open]').forEach(dd => {
      if (!dd.contains(ev.target)) dd.removeAttribute('open');
    });
  });

  let sourceControlArmed = false;
  function applySourceControlArmed() {
    const wrap = document.getElementById('sf-arm-wrap');
    const stEl = document.getElementById('sf-arm-state');
    const grid = document.getElementById('sf-switch-grid');
    if (wrap) wrap.classList.toggle('is-active', sourceControlArmed);
    if (stEl) stEl.textContent = sourceControlArmed ? 'Active' : 'Inactive';
    if (grid) grid.classList.toggle('is-locked', !sourceControlArmed);
    ['orange_pi', 'pc', 'phone'].forEach(k => {
      const b = document.getElementById(`sf-sw-${k}`);
      if (b) b.disabled = !sourceControlArmed;
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    if (window.SMT_I18N) window.SMT_I18N.applyDom();
    renderFooter();
    applyFlowDrawerState();
    applySourceControlArmed();
    window.addEventListener('smt:lang', renderFooter);
    pollTelemetry();
    loadLatestDiag();
    setInterval(pollTelemetry, 4000);
    setInterval(loadLatestDiag, 60000);
    setInterval(tickCountdown, 1000);

    // Soft startup login prompt (once per tab session unless dismissed)
    try {
      const auth = window.SMT_SHELL.getAuth();
      const path = window.location.pathname || '/';
      const skip = path.startsWith('/investor') || path.startsWith('/legal') || path.startsWith('/docs');
      if (!auth.authenticated && !skip && sessionStorage.getItem('smt_login_dismissed') !== '1') {
        setTimeout(() => {
          if (!window.SMT_SHELL.getAuth().authenticated) {
            window.SMT_SHELL.openLoginModal('');
          }
        }, 420);
      }
    } catch (e) {}
  });
})();
