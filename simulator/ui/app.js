(() => {
  const state = {
    data: null,
    logs: [],
    lastLogId: 0,
    clearedBeforeId: 0,
    selectedLogId: null,
    isEditing: false,
    targetSig: '',
    logRenderSig: '',
  };

  const $ = id => document.getElementById(id);

  function escapeHtml(val) {
    return String(val ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function showToast(msg) {
    const bar = $('toast-bar');
    bar.textContent = msg;
    bar.hidden = false;
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => { bar.hidden = true; }, 4500);
  }

  async function api(method, url, body) {
    const opts = { method, headers: { 'Content-Type': 'application/json' } };
    if (body !== undefined) opts.body = JSON.stringify(body);
    const res = await fetch(url, opts);
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(json.error || `HTTP ${res.status}`);
    }
    return json;
  }

  function fmtTime(ms) {
    if (!ms) return 'Never';
    return new Date(ms).toLocaleTimeString();
  }

  function renderHeaderAndToolbar(d) {
    $('site-title').textContent = `${d.site.name} (${d.site.code}) — Virtual ESP32 Fleet`;
    $('site-meta').textContent = `Installation ${d.installation_id} · Target ${d.transport.backend_url} (via ${d.transport.connect_host}:${d.transport.connect_port})`;
    const cockpit = $('cockpit-link');
    cockpit.href = d.transport.backend_url || '#';

    const engineBadge = $('engine-badge');
    const startBtn = $('btn-start-pause');
    if (d.running) {
      engineBadge.textContent = 'RUNNING';
      engineBadge.className = 'status-badge is-running';
      startBtn.textContent = 'Pause Simulation';
      startBtn.className = 'btn btn-warning';
    } else {
      engineBadge.textContent = 'PAUSED';
      engineBadge.className = 'status-badge is-paused';
      startBtn.textContent = 'Start Simulation';
      startBtn.className = 'btn btn-primary';
    }

    const tickSel = $('select-tick');
    if (document.activeElement !== tickSel) {
      tickSel.value = String(d.tick_interval_s);
    }

    const trSel = $('select-transport');
    const mqttOpt = trSel.querySelector('option[value="mqtt"]');
    if (mqttOpt) {
      mqttOpt.disabled = !d.transport.mqtt_available;
      mqttOpt.textContent = d.transport.mqtt_available ? 'MQTT TLS' : 'MQTT TLS (paho-mqtt missing)';
    }
    if (document.activeElement !== trSel) {
      trSel.value = d.transport.mode;
    }

    const tlsChk = $('chk-insecure-tls');
    if (document.activeElement !== tlsChk) {
      tlsChk.checked = Boolean(d.transport.insecure_tls);
    }

    const upBtn = $('btn-uplink-toggle');
    const gwPill = $('gw-status-pill');
    if (d.gateway.uplink_cut) {
      upBtn.textContent = 'Restore Gateway Uplink';
      upBtn.className = 'btn btn-success';
      gwPill.textContent = 'UPLINK CUT (OFFLINE)';
      gwPill.className = 'status-badge is-cut';
    } else {
      upBtn.textContent = 'Cut Gateway Uplink';
      upBtn.className = 'btn btn-danger-outline';
      gwPill.textContent = d.gateway.last_error ? 'UPLINK ERROR' : 'UPLINK ONLINE';
      gwPill.className = d.gateway.last_error ? 'status-badge is-err' : 'status-badge is-running';
    }

    const q = d.gateway.queue;
    $('queue-summary').textContent =
      `Priority Q: ${q.priority_count}/${q.priority_capacity} (${q.priority_bytes} B) · Discarded: ${q.routine_discarded}`;

    const targetSel = $('select-scenario-target');
    const targetSig = d.wearables.map(w => `${w.node_id}|${w.personnel_name}`).join(';');
    if (document.activeElement !== targetSel && targetSig !== state.targetSig) {
      const prevTarget = targetSel.value;
      targetSel.innerHTML = d.wearables
        .map(w => `<option value="${escapeHtml(w.node_id)}">${escapeHtml(w.node_id)} · ${escapeHtml(w.personnel_name)}</option>`)
        .join('');
      if (prevTarget && d.wearables.some(w => w.node_id === prevTarget)) {
        targetSel.value = prevTarget;
      }
      state.targetSig = targetSig;
    }
  }

  function renderInfra(d) {
    const anchorsHtml = d.anchors.map(a => `
      <div class="anchor-chip">
        <div class="anchor-chip-top">
          <strong>${escapeHtml(a.node_id)}</strong>
          <span class="status-badge ${a.online ? 'is-ok' : 'is-err'}">${a.online ? 'ONLINE' : 'OFFLINE'}</span>
        </div>
        <div class="muted">Zone: <span class="mono">${escapeHtml(a.zone_code)}</span> · seq #${a.next_seq}</div>
        <div class="muted">Last HB: ${fmtTime(a.last_heartbeat_ms)}</div>
        <div class="actions-row">
          <button class="btn btn-sm" data-anc-toggle="${escapeHtml(a.node_id)}" data-online="${a.online ? '1' : '0'}">${a.online ? 'Go Offline' : 'Go Online'}</button>
          <button class="btn btn-sm" data-anc-hb="${escapeHtml(a.node_id)}">Heartbeat</button>
        </div>
      </div>
    `).join('');

    const phys = d.physical_nodes || [];
    const physHtml = phys.length
      ? `<div class="physical-box">
           <strong>Physical Hardware Registered on This Site (${phys.length} untouched):</strong>
           <div class="physical-tags">
             ${phys.map(p => `<span class="status-badge is-info">${escapeHtml(p.node_id)} (${escapeHtml(p.role)}) · ${escapeHtml(p.status)}</span>`).join('')}
           </div>
         </div>`
      : `<div class="physical-box">No non-simulated physical nodes registered on this site yet. Physical devices enrolled later will coexist seamlessly alongside <span class="mono">${escapeHtml(d.gateway.node_id)}</span>.</div>`;

    $('infra-body').innerHTML = `
      <div class="muted">
        Virtual Gateway: <strong class="mono">${escapeHtml(d.gateway.node_id)}</strong> (${escapeHtml(d.gateway.hardware_id)})
        · Last Receipt: ${fmtTime(d.gateway.last_receipt_at_ms)}
        ${d.gateway.last_error ? `· <span style="color:#fca5a5">${escapeHtml(d.gateway.last_error)}</span>` : ''}
      </div>
      <div class="anchor-strip">${anchorsHtml}</div>
      ${physHtml}
    `;
  }

  function renderWearables(d) {
    if (state.isEditing) return;
    const grid = $('wearables-grid');
    const zonesOpts = zone => d.zones.map(z =>
      `<option value="${escapeHtml(z.code)}" ${z.code === zone ? 'selected' : ''}>${escapeHtml(z.code)} — ${escapeHtml(z.name)}</option>`
    ).join('');
    const anchorOpts = aid => d.anchors.map(a =>
      `<option value="${escapeHtml(a.node_id)}" ${a.node_id === aid ? 'selected' : ''}>${escapeHtml(a.node_id)} (${escapeHtml(a.zone_code)})</option>`
    ).join('');

    grid.innerHTML = d.wearables.map(w => {
      const isLegacy = w.profile === 'mq7_legacy';
      return `
        <div class="wearable-card ${w.fall_detected ? 'has-fall' : ''}" data-wearable="${escapeHtml(w.node_id)}">
          <div class="wearable-head">
            <div>
              <div class="wearable-title">${escapeHtml(w.node_id)} <span class="status-badge is-info">${isLegacy ? 'MQ-7 Legacy' : 'BME688'}</span></div>
              <div class="wearable-sub">${escapeHtml(w.personnel_name)} · <span class="mono">${escapeHtml(w.hardware_id)}</span> · seq #${w.next_seq}</div>
            </div>
            <button class="btn btn-sm ${w.online ? 'btn-success' : 'btn-danger'}" data-w-online="${escapeHtml(w.node_id)}" data-val="${w.online ? '0' : '1'}">${w.online ? 'ONLINE' : 'OFFLINE'}</button>
          </div>

          <div class="control-grid">
            <label class="field-box">
              <span>Target Zone</span>
              <select data-w-field="zone_code" data-id="${escapeHtml(w.node_id)}">${zonesOpts(w.zone_code)}</select>
            </label>
            <label class="field-box">
              <span>Direct Anchor</span>
              <select data-w-field="anchor_id" data-id="${escapeHtml(w.node_id)}">${anchorOpts(w.anchor_id)}</select>
            </label>
            <label class="field-box">
              <span>Link Evidence</span>
              <select data-w-field="link_state" data-id="${escapeHtml(w.node_id)}">
                ${['CURRENT', 'TRANSITIONING', 'AMBIGUOUS', 'LAST_KNOWN', 'UNKNOWN'].map(s =>
                  `<option value="${s}" ${w.link_state === s ? 'selected' : ''}>${s}</option>`
                ).join('')}
              </select>
            </label>
            <label class="field-box">
              <span>Mesh Hop</span>
              <select data-w-field="hop" data-id="${escapeHtml(w.node_id)}">
                <option value="1" ${w.hop === 1 ? 'selected' : ''}>hop = 1 (Direct Anchor)</option>
                <option value="2" ${w.hop === 2 ? 'selected' : ''}>hop = 2 (Relay - Non-qualifying)</option>
              </select>
            </label>

            ${isLegacy ? `
              <label class="field-box">
                <span>CO Gas (ppm)</span>
                <input type="number" step="0.5" min="0" max="500" value="${w.co_ppm}" data-w-num="co_ppm" data-id="${escapeHtml(w.node_id)}">
              </label>
            ` : `
              <label class="field-box">
                <span>Temp (°C)</span>
                <input type="number" step="0.5" min="-20" max="70" value="${w.temp_c}" data-w-num="temp_c" data-id="${escapeHtml(w.node_id)}">
              </label>
              <label class="field-box">
                <span>Humidity (%)</span>
                <input type="number" step="1" min="0" max="100" value="${w.humidity_pct}" data-w-num="humidity_pct" data-id="${escapeHtml(w.node_id)}">
              </label>
              <label class="field-box">
                <span>Gas Resistance (Ω)</span>
                <input type="number" step="500" min="500" max="500000" value="${Math.round(w.gas_resistance_ohm)}" data-w-num="gas_resistance_ohm" data-id="${escapeHtml(w.node_id)}">
              </label>
            `}
            <label class="field-box">
              <span>Battery (V)</span>
              <input type="number" step="0.05" min="2.8" max="4.25" value="${w.battery_v}" data-w-num="battery_v" data-id="${escapeHtml(w.node_id)}">
            </label>
            <label class="field-box">
              <span>RSSI (dBm)</span>
              <input type="number" step="1" min="-110" max="-20" value="${w.rssi}" data-w-num="rssi" data-id="${escapeHtml(w.node_id)}">
            </label>
          </div>

          <div class="toggles-row">
            <label class="inline-check"><input type="checkbox" ${w.auto_drift ? 'checked' : ''} data-w-chk="auto_drift" data-id="${escapeHtml(w.node_id)}"> Auto drift</label>
            <label class="inline-check"><input type="checkbox" ${w.fault_env ? 'checked' : ''} data-w-chk="fault_env" data-id="${escapeHtml(w.node_id)}"> Fault Env</label>
            <label class="inline-check"><input type="checkbox" ${w.fault_motion ? 'checked' : ''} data-w-chk="fault_motion" data-id="${escapeHtml(w.node_id)}"> Fault IMU</label>
            <label class="inline-check"><input type="checkbox" ${w.fault_battery ? 'checked' : ''} data-w-chk="fault_battery" data-id="${escapeHtml(w.node_id)}"> Fault Batt</label>
            <label class="inline-check" title="Warning: Django hides live projection when sim=true"><input type="checkbox" ${w.sim_flag ? 'checked' : ''} data-w-chk="sim_flag" data-id="${escapeHtml(w.node_id)}"> Mark sim=true</label>
          </div>

          <div class="actions-row">
            <button class="btn btn-sm btn-primary" data-w-act="telemetry" data-id="${escapeHtml(w.node_id)}">Send Telemetry</button>
            <button class="btn btn-sm" data-w-act="heartbeat" data-id="${escapeHtml(w.node_id)}">Heartbeat</button>
            <button class="btn btn-sm btn-danger" data-w-act="panic_sos" data-id="${escapeHtml(w.node_id)}">SOS Panic</button>
            <button class="btn btn-sm btn-danger" data-w-act="man_down" data-id="${escapeHtml(w.node_id)}">Man Down</button>
            <button class="btn btn-sm btn-warning" data-w-act="gas_warning" data-id="${escapeHtml(w.node_id)}">Gas Warn</button>
            <button class="btn btn-sm btn-danger" data-w-act="gas_critical" data-id="${escapeHtml(w.node_id)}">Gas Crit</button>
            <button class="btn btn-sm btn-warning" data-w-act="low_battery" data-id="${escapeHtml(w.node_id)}">Low Batt</button>
            <button class="btn btn-sm btn-success" data-w-act="local_ack" data-id="${escapeHtml(w.node_id)}">Local 2s Ack</button>
          </div>
        </div>
      `;
    }).join('');
  }

  function renderPending(d) {
    const body = $('pending-body');
    const items = d.pending_nodes || [];
    if (!items.length) {
      body.innerHTML = `<p class="muted">No virtual nodes waiting for commissioning. Click <strong>+ Spawn Virtual ESP32</strong> to send a <span class="mono">PROV_REQ</span> beacon, then commission it from the Production Cockpit's Gateways page.</p>`;
      return;
    }
    body.innerHTML = items.map(p => `
      <div class="pending-card">
        <div class="wearable-head">
          <div>
            <strong>PROV-${escapeHtml(p.hardware_id)}</strong>
            <span class="muted mono">(${escapeHtml(p.chip_mac)})</span>
          </div>
          <div>
            <span class="status-badge ${p.clock_synced ? 'is-ok' : 'is-paused'}">${p.clock_synced ? 'TIME_RESPONSE ✓' : 'Clock Unsynced'}</span>
            <span class="status-badge is-info">${escapeHtml(p.status)}</span>
          </div>
        </div>
        <div class="key-row">
          <span class="muted">Device Key:</span>
          <span class="key-text">${escapeHtml(p.key_hex)}</span>
          <button class="btn btn-sm" data-copy-key="${escapeHtml(p.key_hex)}">Copy Key</button>
          <button class="btn btn-sm ${p.key_preenrolled ? 'btn-success' : 'btn-primary'}" data-enroll-key="${escapeHtml(p.hardware_id)}">
            ${p.key_preenrolled ? 'Key Installed ✓' : 'Pre-Enroll Key in Docker'}
          </button>
          <button class="btn btn-sm" data-send-beacon="${escapeHtml(p.hardware_id)}">Send Beacon</button>
        </div>
      </div>
    `).join('');
  }

  function renderInspector(d) {
    const s = d.stats;
    $('stats-row').innerHTML = `
      <span class="status-badge is-ok">OK ${s.sent_ok}</span>
      <span class="status-badge is-info">Proofs ${s.receipts_verified}</span>
      <span class="status-badge is-paused">Cmds ${s.commands_confirmed}</span>
      <span class="status-badge ${s.sent_failed ? 'is-err' : ''}">Failed ${s.sent_failed}</span>
    `;

    const filter = $('log-filter').value;
    const filtered = state.logs
      .filter(l => l.id > state.clearedBeforeId)
      .filter(l => {
        if (filter === 'priority') return l.event_type === 'ALERT' || l.event_type === 'LOCAL_ACK';
        if (filter === 'errors') return !l.ok || l.queued;
        if (filter === 'commissioning') return l.event_type === 'PROV_REQ' || l.event_type === 'TIME_SYNC' || l.event_type.startsWith('CMD_');
        return true;
      })
      .slice()
      .reverse();

    const list = $('log-list');
    const logSig = `${filter}|${state.selectedLogId ?? ''}|${filtered.map(l => `${l.id}:${l.ok}:${l.queued}`).join(',')}`;
    if (logSig !== state.logRenderSig) {
      const prevScroll = list.scrollTop;
      list.innerHTML = filtered.map(l => {
        const badgeCls = l.queued && !l.ok ? 'is-paused' : l.ok ? 'is-ok' : 'is-err';
        const statusText = l.queued && !l.ok ? 'BUFFERED' : l.ok ? `${l.status_code} ${l.receipt_verified ? 'Proof ✓' : 'OK'}` : `ERR ${l.status_code}`;
        return `
          <div class="log-row ${l.id === state.selectedLogId ? 'is-selected' : ''}" data-log-id="${l.id}">
            <div class="log-row-top">
              <span><strong>${escapeHtml(l.event_type)}</strong> · <span class="mono">${escapeHtml(l.sender_id)}</span> #${l.seq}</span>
              <span class="status-badge ${badgeCls}">${escapeHtml(statusText)}</span>
            </div>
            <div class="log-row-sub">${escapeHtml(l.summary || l.error || '')} ${l.latency_ms ? `(${l.latency_ms} ms)` : ''}</div>
          </div>
        `;
      }).join('') || `<div class="log-row muted">No wire events matching filter yet.</div>`;
      list.scrollTop = prevScroll;
      state.logRenderSig = logSig;
    }

    if (state.selectedLogId !== null) {
      const found = state.logs.find(l => l.id === state.selectedLogId);
      if (found) {
        $('payload-json').textContent = JSON.stringify(
          {
            meta: {
              event_type: found.event_type,
              sender_id: found.sender_id,
              hardware_id: found.hardware_id,
              seq: found.seq,
              transport: found.transport,
              status_code: found.status_code,
              receipt_verified: found.receipt_verified,
              error: found.error,
            },
            request_frame: found.request_frame,
            response_body: found.response_body,
          },
          null,
          2
        );
      }
    }
  }

  async function refreshAll() {
    try {
      const [s, logsResp] = await Promise.all([
        api('GET', '/api/state'),
        api('GET', `/api/logs?since=${state.lastLogId}`),
      ]);
      state.data = s;
      if (Array.isArray(logsResp.logs) && logsResp.logs.length) {
        state.logs.push(...logsResp.logs);
        if (state.logs.length > 250) {
          state.logs = state.logs.slice(-250);
        }
        state.lastLogId = state.logs[state.logs.length - 1].id;
      }
      renderHeaderAndToolbar(s);
      renderInfra(s);
      renderWearables(s);
      renderPending(s);
      renderInspector(s);
    } catch (err) {
      $('conn-pill').textContent = `UI error: ${err.message}`;
      $('conn-pill').className = 'conn-pill is-err';
    }
  }

  // Event bindings
  $('btn-start-pause').addEventListener('click', async () => {
    try {
      const running = state.data && state.data.running;
      await api('POST', running ? '/api/engine/pause' : '/api/engine/start', {});
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('select-tick').addEventListener('change', async ev => {
    try {
      await api('POST', '/api/engine/config', { tick_interval_s: Number(ev.target.value) });
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('select-transport').addEventListener('change', async ev => {
    try {
      await api('POST', '/api/engine/config', { transport_mode: ev.target.value });
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('chk-insecure-tls').addEventListener('change', async ev => {
    try {
      await api('POST', '/api/engine/config', { insecure_tls: ev.target.checked });
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('btn-test-conn').addEventListener('click', async () => {
    const pill = $('conn-pill');
    pill.textContent = 'Testing...';
    pill.className = 'conn-pill';
    try {
      const res = await api('POST', '/api/connection/test', {});
      if (res.health_ok && (res.gateway_heartbeat.delivered || res.uplink_cut)) {
        pill.textContent = res.uplink_cut ? 'Health OK (Uplink Cut)' : 'HTTPS + Auth ✓';
        pill.className = 'conn-pill is-ok';
      } else {
        pill.textContent = res.health_error || 'Heartbeat Failed';
        pill.className = 'conn-pill is-err';
      }
      await refreshAll();
    } catch (e) {
      pill.textContent = e.message;
      pill.className = 'conn-pill is-err';
    }
  });

  $('btn-uplink-toggle').addEventListener('click', async () => {
    try {
      const cut = !(state.data && state.data.gateway.uplink_cut);
      await api('POST', '/api/gateway/uplink', { cut });
      showToast(cut ? 'Gateway uplink cut — events now buffer in priority queue.' : 'Gateway uplink restored — draining buffered frames.');
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('btn-gw-hb').addEventListener('click', async () => {
    try { await api('POST', '/api/gateway/heartbeat', {}); await refreshAll(); } catch (e) { showToast(e.message); }
  });

  $('btn-gw-flush').addEventListener('click', async () => {
    try {
      const res = await api('POST', '/api/gateway/flush', {});
      showToast(`Flushed ${res.flushed} queued item(s).`);
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  document.querySelectorAll('.scenario-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      try {
        const scenario = btn.dataset.scenario;
        const target = $('select-scenario-target').value || undefined;
        await api('POST', `/api/scenarios/${encodeURIComponent(scenario)}`, { node_id: target });
        showToast(`Scenario '${scenario}' executed.`);
        await refreshAll();
      } catch (e) { showToast(e.message); }
    });
  });

  $('btn-spawn-pending').addEventListener('click', async () => {
    try {
      await api('POST', '/api/pending/spawn', {});
      showToast('Spawned uncommissioned virtual ESP32 beacon.');
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  $('infra-body').addEventListener('click', async ev => {
    const tBtn = ev.target.closest('[data-anc-toggle]');
    if (tBtn) {
      const online = tBtn.dataset.online !== '1';
      await api('POST', `/api/anchors/${encodeURIComponent(tBtn.dataset.ancToggle)}/update`, { online }).catch(e => showToast(e.message));
      await refreshAll();
      return;
    }
    const hbBtn = ev.target.closest('[data-anc-hb]');
    if (hbBtn) {
      await api('POST', `/api/anchors/${encodeURIComponent(hbBtn.dataset.ancHb)}/update`, { heartbeat: true }).catch(e => showToast(e.message));
      await refreshAll();
    }
  });

  const wearablesGrid = $('wearables-grid');
  wearablesGrid.addEventListener('focusin', ev => {
    if (ev.target.matches('input:not([type="checkbox"]), select')) {
      state.isEditing = true;
    }
  });
  wearablesGrid.addEventListener('focusout', () => {
    setTimeout(() => {
      const active = document.activeElement;
      if (!active || !wearablesGrid.contains(active) || !active.matches('input:not([type="checkbox"]), select')) {
        state.isEditing = false;
      }
    }, 100);
  });

  wearablesGrid.addEventListener('change', async ev => {
    const target = ev.target;
    const id = target.dataset.id;
    if (!id) return;
    try {
      if (target.dataset.wField) {
        const val = target.dataset.wField === 'hop' ? Number(target.value) : target.value;
        await api('POST', `/api/wearables/${encodeURIComponent(id)}/update`, { [target.dataset.wField]: val });
      } else if (target.dataset.wNum) {
        const rawVal = target.value.trim();
        const parsedVal = Number(rawVal);
        if (!rawVal || !Number.isFinite(parsedVal)) {
          showToast('Enter a valid numeric value.');
          state.isEditing = false;
          await refreshAll();
          return;
        }
        await api('POST', `/api/wearables/${encodeURIComponent(id)}/update`, { [target.dataset.wNum]: parsedVal });
      } else if (target.dataset.wChk) {
        await api('POST', `/api/wearables/${encodeURIComponent(id)}/update`, { [target.dataset.wChk]: Boolean(target.checked) });
      }
      state.isEditing = false;
      await refreshAll();
    } catch (e) { showToast(e.message); }
  });

  wearablesGrid.addEventListener('click', async ev => {
    const onBtn = ev.target.closest('[data-w-online]');
    if (onBtn) {
      state.isEditing = false;
      try {
        await api('POST', `/api/wearables/${encodeURIComponent(onBtn.dataset.wOnline)}/update`, {
          online: onBtn.dataset.val === '1',
        });
        await refreshAll();
      } catch (e) { showToast(e.message); }
      return;
    }
    const actBtn = ev.target.closest('[data-w-act]');
    if (actBtn) {
      state.isEditing = false;
      try {
        await api('POST', `/api/wearables/${encodeURIComponent(actBtn.dataset.id)}/action`, {
          action: actBtn.dataset.wAct,
        });
        await refreshAll();
      } catch (e) { showToast(e.message); }
    }
  });

  $('pending-body').addEventListener('click', async ev => {
    const copyBtn = ev.target.closest('[data-copy-key]');
    if (copyBtn) {
      navigator.clipboard?.writeText(copyBtn.dataset.copyKey).then(() => showToast('Copied 64-hex device key to clipboard.'));
      return;
    }
    const enrollBtn = ev.target.closest('[data-enroll-key]');
    if (enrollBtn) {
      try {
        await api('POST', `/api/pending/${encodeURIComponent(enrollBtn.dataset.enrollKey)}/enroll-key`, {});
        showToast(`Pre-enrolled ${enrollBtn.dataset.enrollKey} key into Docker.`);
        await refreshAll();
      } catch (e) { showToast(e.message); }
      return;
    }
    const beaconBtn = ev.target.closest('[data-send-beacon]');
    if (beaconBtn) {
      try {
        await api('POST', `/api/pending/${encodeURIComponent(beaconBtn.dataset.sendBeacon)}/beacon`, {});
        await refreshAll();
      } catch (e) { showToast(e.message); }
    }
  });

  $('log-filter').addEventListener('change', () => state.data && renderInspector(state.data));
  $('btn-clear-logs').addEventListener('click', () => {
    state.clearedBeforeId = state.lastLogId;
    state.selectedLogId = null;
    $('payload-json').textContent = 'Cleared.';
    if (state.data) renderInspector(state.data);
  });
  $('log-list').addEventListener('click', ev => {
    const row = ev.target.closest('[data-log-id]');
    if (!row) return;
    state.selectedLogId = Number(row.dataset.logId);
    if (state.data) renderInspector(state.data);
  });

  refreshAll();
  setInterval(refreshAll, 1500);
})();
