/* NEXUS · cliente web. Sin estilos ni scripts en línea (CSP estricta). */
(() => {
  'use strict';

  const $ = (selector, root = document) => root.querySelector(selector);
  const HISTORY_KEY = 'nexus.history.v1';
  const MAX_HISTORY = 20;
  let HIST = [];
  let BUSY = false;
  let authRole = null;
  let controller = null;
  let lossCurve = [];

  // ---------------------------------------------------------------- interfaz
  const THEME_KEY = 'nexus.theme.v1';

  function applyTheme(theme) {
    const next = theme === 'light' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    const button = $('#b-theme');
    if (button) {
      button.textContent = next === 'light' ? '☀' : '☾';
      button.setAttribute('aria-label', next === 'light' ? 'Cambiar a tema oscuro' : 'Cambiar a tema claro');
    }
    try { localStorage.setItem(THEME_KEY, next); } catch (_) { /* sin almacenamiento */ }
  }

  function initTheme() {
    let saved = '';
    try { saved = localStorage.getItem(THEME_KEY) || ''; } catch (_) { /* sin almacenamiento */ }
    if (!saved && window.matchMedia) {
      saved = window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
    }
    applyTheme(saved);
  }

  function setPanel(open) {
    document.body.classList.toggle('panel-open', open);
    $('#b-panel').setAttribute('aria-expanded', String(open));
    $('#scrim').hidden = !open;
  }

  function applyRole(data) {
    const admin = Boolean(data.admin_enabled);
    document.querySelectorAll('[data-admin]').forEach(node => { node.hidden = !admin; });
    document.querySelectorAll('[data-admin-panel]').forEach(node => { node.hidden = !admin; });
    document.querySelectorAll('[data-auth]').forEach(node => { node.hidden = !authRole; });
  }

  function autosize() {
    const box = $('#q');
    box.style.height = 'auto';
    box.style.height = Math.min(box.scrollHeight, 190) + 'px';
  }

  // ---------------------------------------------------------------- utilidades
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function token(key) {
    try { return sessionStorage.getItem(key) || ''; } catch (_) { return ''; }
  }
  function setToken(key, value) {
    try { value ? sessionStorage.setItem(key, value) : sessionStorage.removeItem(key); } catch (_) { /* modo privado */ }
  }

  function saveHistory() {
    HIST = HIST.slice(-MAX_HISTORY);
    try { localStorage.setItem(HISTORY_KEY, JSON.stringify({ at: Date.now(), items: HIST })); } catch (_) { /* sin almacenamiento */ }
  }
  function loadHistory() {
    try {
      const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || 'null');
      if (!raw || !Array.isArray(raw.items)) return [];
      return raw.items.filter(item => item && (item.role === 'user' || item.role === 'assistant')
        && typeof item.content === 'string').slice(-MAX_HISTORY);
    } catch (_) { return []; }
  }

  async function apiFetch(url, options = {}) {
    const perform = bearer => {
      const headers = new Headers(options.headers || {});
      if (bearer) headers.set('Authorization', 'Bearer ' + bearer);
      return fetch(url, { ...options, headers });
    };
    let bearer = token('nexusUserToken');
    let response = await perform(bearer);
    if (response.status === 401) {
      let body = {};
      try { body = await response.clone().json(); } catch (_) { body = {}; }
      if (body.code === 'NEXUS_USER_AUTH_REQUIRED') {
        const value = window.prompt('Clave de usuario de Sábado:') || '';
        if (value) {
          setToken('nexusUserToken', value);
          response = await perform(value);
        }
      }
    }
    return response;
  }

  async function errorMessage(response) {
    let body = {};
    try { body = await response.json(); } catch (_) { body = {}; }
    return body.error || response.statusText || ('HTTP ' + response.status);
  }

  // -------------------------------------------------------------------- render
  function bubble(role, text) {
    const wrap = el('div', 'msg ' + role);
    if (role === 'ai') {
      const img = el('img', 'avatar');
      img.src = '/nexus-avatar.svg';
      img.alt = '';
      img.width = 38; img.height = 38;
      const content = el('div', 'ai-content');
      const body = el('div', 'body', text);
      content.appendChild(body);
      wrap.append(img, content);
    } else {
      wrap.textContent = text;
    }
    $('#log').appendChild(wrap);
    $('#log').scrollTop = $('#log').scrollHeight;
    return wrap;
  }

  function aiCard() {
    const wrap = el('div', 'msg ai');
    const img = el('img', 'avatar');
    img.src = '/nexus-avatar.svg';
    img.alt = '';
    img.width = 38; img.height = 38;
    const content = el('div', 'ai-content');
    const trace = el('div', 'trace');
    trace.hidden = true;
    const body = el('div', 'body');
    const cursor = el('span', 'cur');
    body.appendChild(cursor);
    content.append(trace, body);
    wrap.append(img, content);
    $('#log').appendChild(wrap);
    $('#log').scrollTop = $('#log').scrollHeight;
    return { wrap, trace, body, cursor };
  }

  function traceLine(container, title, detail) {
    container.hidden = false;
    const row = el('div');
    row.appendChild(el('span', 't', title));
    if (detail) row.appendChild(document.createTextNode(' ' + detail));
    container.appendChild(row);
    $('#log').scrollTop = $('#log').scrollHeight;
  }

  function sourcesBlock(sources) {
    if (!Array.isArray(sources) || !sources.length) return null;
    const box = el('div', 'cite');
    box.appendChild(el('strong', null, 'Fuentes'));
    const list = el('ul');
    sources.forEach(source => {
      const item = el('li', null,
        `[${source.id || '?'}] ${source.src || '?'} · ${source.score ?? ''} · ` +
        String(source.text || '').slice(0, 180) + '…');
      list.appendChild(item);
    });
    box.appendChild(list);
    return box;
  }

  function welcome() {
    const log = $('#log');
    log.textContent = '';
    const card = el('div', 'msg ai');
    const img = el('img', 'avatar');
    img.src = '/nexus-avatar.svg';
    img.alt = '';
    img.width = 38; img.height = 38;
    const content = el('div', 'ai-content');
    const note = el('div', 'welcome');
    note.append(
      document.createTextNode('Soy Sábado. El motor activo y el estado del corpus aparecen arriba. '),
      document.createTextNode('Puedes preguntar, abrir la '),
      Object.assign(el('a', null, 'simulación con avatar'), { href: '/avatar-demo.html' }),
      document.createTextNode(' o pedir una búsqueda en el corpus.')
    );
    content.appendChild(note);
    card.append(img, content);
    log.appendChild(card);
  }

  function restoreHistory() {
    HIST = loadHistory();
    if (!HIST.length) { welcome(); return; }
    welcome();
    HIST.forEach(item => bubble(item.role === 'user' ? 'me' : 'ai', item.content));
    const note = el('div', 'statusline');
    note.textContent = 'Historial restaurado de esta sesión.';
    $('#statusline').textContent = note.textContent;
  }

  // --------------------------------------------------------------------- chat
  function setBusy(value) {
    BUSY = value;
    $('#s').disabled = value;
    $('#stop').disabled = !value;
  }

  async function send() {
    const input = $('#q');
    const question = input.value.trim();
    if (!question || BUSY) return;
    input.value = '';
    setBusy(true);
    $('#statusline').textContent = '';
    bubble('me', question);
    const card = aiCard();
    let acc = '';
    controller = new AbortController();
    const payload = { message: question, history: HIST.slice(-6) };
    try {
      let headers = { 'Content-Type': 'application/json', 'X-Nexus-Api-Token': token('nexusApiToken') };
      let response = await apiFetch('/api/chat', {
        method: 'POST', headers, body: JSON.stringify(payload), signal: controller.signal
      });
      if (response.status === 401 && !token('nexusApiToken')) {
        const value = window.prompt('Token de acceso (NEXUS_API_TOKEN):') || '';
        if (value) {
          setToken('nexusApiToken', value);
          headers = { ...headers, 'X-Nexus-Api-Token': value };
          response = await apiFetch('/api/chat', {
            method: 'POST', headers, body: JSON.stringify(payload), signal: controller.signal
          });
        }
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      await readStream(response, card, question, text => {
        acc += text;
        card.body.textContent = acc;
        card.body.appendChild(card.cursor);
        $('#log').scrollTop = $('#log').scrollHeight;
      });
    } catch (error) {
      card.cursor.remove();
      if (error.name === 'AbortError') {
        card.body.textContent = acc || '';
        card.body.appendChild(el('div', 'note', 'Generación detenida por el usuario.'));
      } else {
        const box = el('div', 'warn', 'No se pudo completar: ' + (error.message || error));
        card.body.textContent = acc || '';
        card.body.appendChild(box);
        const retry = el('button', 'g small retry', 'Reintentar');
        retry.type = 'button';
        retry.addEventListener('click', () => {
          card.wrap.remove();
          input.value = question;
          send();
        });
        card.body.appendChild(retry);
      }
    } finally {
      controller = null;
      setBusy(false);
    }
  }

  async function readStream(response, card, question, onToken) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finished = false;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index;
      while ((index = buffer.indexOf('\n\n')) >= 0) {
        const raw = buffer.slice(0, index).trim();
        buffer = buffer.slice(index + 2);
        if (!raw.startsWith('data:')) continue;
        let event;
        try { event = JSON.parse(raw.slice(5)); } catch (_) { continue; }
        if (event.type === 'start') setEngine(event.engine);
        else if (event.type === 'tool') {
          traceLine(card.trace, '▸ ' + String(event.tool || ''),
            JSON.stringify(event.args || {}));
          const pre = el('pre', null, String(event.obs || '').slice(0, 420));
          card.trace.appendChild(pre);
        } else if (event.type === 'candidate') {
          traceLine(card.trace, '◇ muestra ' + event.i + ':', String(event.answer || '').slice(0, 90));
        } else if (event.type === 'meta') {
          traceLine(card.trace, '· plan', String(event.plan || '') + ' · k=' + event.k);
        } else if (event.type === 'route') {
          traceLine(card.trace, '· ruta', 'prefiere ' + event.prefers + ' (margen ' + event.margin + ')');
        } else if (event.type === 'token') {
          onToken(event.text || '');
        } else if (event.type === 'done') {
          finished = true;
          card.cursor.remove();
          card.body.textContent = event.answer || '(sin respuesta)';
          const localDirect = event.verify_ok === null;
          const verification = localDirect ? 'modelo local · sin verificador'
            : event.verify_ok ? '✓ verificado' : '⚠ verificador pidió revisión';
          const voteLabel = localDirect ? 'una muestra'
            : 'votos ' + (event.votes ?? 1) + '/' + (event.k ?? 1);
          const badge = el('div', 'vb ' + (localDirect ? '' : event.verify_ok ? 'vok' : 'vbad'),
            verification + ' · ' + voteLabel);
          card.body.appendChild(badge);
          if (event.verify_note) card.body.appendChild(el('div', 'note', event.verify_note));
          const sources = sourcesBlock(event.sources);
          if (sources) card.body.appendChild(sources);
          if (event.usage) {
            card.body.appendChild(el('div', 'note',
              'tokens ' + (event.usage.in || 0) + ' entrada / ' + (event.usage.out || 0) + ' salida' +
              (event.cost_usd ? ' · coste ~' + event.cost_usd + ' USD' : '')));
          }
          HIST.push({ role: 'user', content: question },
                    { role: 'assistant', content: event.answer || '' });
          saveHistory();
          status();
        } else if (event.type === 'error') {
          finished = true;
          card.cursor.remove();
          card.body.appendChild(el('div', 'warn', String(event.message || 'error')));
        }
      }
    }
    if (!finished) {
      card.cursor.remove();
      card.body.appendChild(el('div', 'note', 'La conexión terminó antes de completar la respuesta.'));
    }
  }

  // ------------------------------------------------------------------- estado
  function setEngine(engine) {
    if (!engine) return;
    const label = engine.local
      ? (engine.params_M ? 'local ' + engine.params_M + 'M' : 'local')
      : engine.kind === 'local'
        ? 'local ' + (engine.params_M ?? '?') + 'M'
        : engine.kind === 'harness'
        ? 'arnés sin LLM'
        : engine.kind === 'router'
          ? 'router (' + (engine.last || 'auto') + ')'
          : (engine.provider || 'api') + ' · ' + (engine.model || '');
    const pill = $('#p-eng');
    pill.textContent = 'motor: ';
    pill.appendChild(el('b', null, label));
  }

  function renderStatus(data) {
    authRole = data.auth_role || null;
    applyRole(data);
    const st = $('#st');
    st.textContent = '';
    const training = data.train || {};
    const last = training.last || {};
    const rows = [
      ['proveedor', data.provider || '—'],
      ['checkpoint', (training.steps_done ?? 0) + ' pasos'],
      ['loss val', last.val != null ? Number(last.val).toFixed(3) : '—'],
      ['perplejidad', last.val != null ? Math.exp(last.val).toFixed(1) : '—'],
      ['documentos', String(data.docs_indexed ?? 0)],
      ['parámetros', data.engine && data.engine.params_M ? data.engine.params_M + 'M' : '—'],
      ['modelo mini', data.mini ? data.mini.docs + ' pasajes · ' + data.mini.steps + ' pasos' : 'sin entrenar'],
      ['tareas', Object.entries(data.tasks || {})
        .filter(([, value]) => value && value.state && value.state !== 'idle')
        .map(([name, value]) => name + ': ' + value.state).join(' · ') || 'inactivas']
    ];
    rows.forEach(([key, value]) => {
      const row = el('div', 'kv');
      row.append(el('span', null, key), el('b', null, value));
      st.appendChild(row);
    });
    if (data.engine) setEngine(data.engine);
    else if (data.harness_available) setEngine({ kind: 'harness' });
    if (data.error) st.appendChild(el('div', 'warn', String(data.error)));
    $('#p-docs').textContent = 'corpus: ';
    $('#p-docs').appendChild(el('b', null, (data.docs_indexed || 0) + ' frags'));
    $('#p-step').textContent = 'entrenado: ';
    $('#p-step').appendChild(el('b', null, (training.steps_done ?? 0) + ' pasos'));
    lossCurve = training.curve || [];
    drawChart();
    $('#b-train').disabled = !data.admin_enabled;
    $('#b-eval').disabled = !data.admin_enabled;
    if (data.eval) renderBenchmark(data.eval);
  }

  function renderBenchmark(report) {
    const results = report.results || {};
    const arms = Object.keys(results);
    const box = $('#ev');
    box.textContent = '';
    if (!arms.length) { box.appendChild(el('div', 'note', 'Sin resultados.')); return; }
    const table = el('table');
    const head = el('tr');
    ['brazo', 'exactitud', ''].forEach(title => head.appendChild(el('th', null, title)));
    table.appendChild(head);
    arms.forEach(arm => {
      const item = results[arm];
      const accuracy = Number(item.acc) || 0;
      const row = el('tr');
      row.appendChild(el('td', null, arm));
      const cell = el('td');
      cell.append(el('b', null, (accuracy * 100).toFixed(1) + '%'),
        document.createTextNode(' ' + (item.ok || 0) + '/' + (item.n || 0)));
      row.appendChild(cell);
      const barCell = el('td');
      const bar = el('div', 'bar');
      const fill = el('i');
      fill.style.width = Math.max(0, Math.min(100, accuracy * 100)).toFixed(0) + '%';
      bar.appendChild(fill);
      barCell.appendChild(bar);
      row.appendChild(barCell);
      table.appendChild(row);
    });
    box.appendChild(table);
    box.appendChild(el('div', 'note', 'semilla ' + report.seed + ' · ' + arms.length + ' brazos · motor ' +
      (report.engine && report.engine.kind ? report.engine.kind : '?')));
    $('#p-eval').textContent = 'bench: ';
    const best = arms.reduce((top, arm) => (Number(results[arm].acc) > Number(results[top].acc) ? arm : top), arms[0]);
    $('#p-eval').appendChild(el('b', null, best + ' ' + (Number(results[best].acc) * 100).toFixed(0) + '%'));
  }

  function drawChart() {
    const canvas = $('#loss');
    if (!canvas) return;
    const context = canvas.getContext('2d');
    context.clearRect(0, 0, canvas.width, canvas.height);
    const values = lossCurve.map(point => point.val ?? point.train).filter(Number.isFinite);
    if (values.length < 2) return;
    const max = Math.max(...values);
    const min = Math.min(...values);
    context.strokeStyle = '#5eead4';
    context.lineWidth = 2;
    context.beginPath();
    values.forEach((value, index) => {
      const x = 8 + index / (values.length - 1) * (canvas.width - 16);
      const y = canvas.height - 10 - ((value - min) / ((max - min) || 1)) * (canvas.height - 24);
      index ? context.lineTo(x, y) : context.moveTo(x, y);
    });
    context.stroke();
    context.fillStyle = '#7b879c';
    context.font = '11px ui-monospace,monospace';
    context.fillText('val ' + values[values.length - 1].toFixed(3), 8, 13);
    context.fillText('min ' + min.toFixed(3), canvas.width - 88, 13);
  }

  async function status() {
    try {
      const response = await apiFetch('/api/status');
      if (!response.ok) return;
      const data = await response.json();
      renderStatus(data);
      if (authRole === 'admin' || token('nexusAdminToken')) loadMcp();
    } catch (_) { /* servidor no disponible */ }
  }

  // ------------------------------------------------------------------- admin
  async function adminFetch(path, options = {}) {
    const headers = new Headers(options.headers || {});
    const adminToken = token('nexusAdminToken');
    if (adminToken) headers.set('X-Nexus-Admin-Token', adminToken);
    return apiFetch(path, { ...options, headers });
  }

  function renderMcp(data) {
    const box = $('#mcp-status');
    box.textContent = '';
    const summary = el('div', 'kv');
    const connected = Number(data.connected || 0);
    const state = data.enabled
      ? (connected ? 'conectado · ' + connected : 'habilitado · sin conexiones')
      : 'desactivado';
    summary.append(el('span', null, 'estado'), el('b', null, state));
    box.appendChild(summary);
    if (!data.configured) {
      box.appendChild(el('p', 'note',
        'No hay servidores MCP configurados. Añade uno en nexus/config.json; este panel no crea comandos.'));
    }
    (data.servers || []).forEach(server => {
      const item = el('div', 'mcp-server');
      const title = el('div', 'kv');
      const labels = { connected: 'conectado', disconnected: 'desconectado',
        error: 'error', disabled: 'deshabilitado' };
      title.append(el('span', null, 'servidor'),
        el('b', null, String(server.name) + ' · ' + (labels[server.state] || server.state)));
      item.appendChild(title);
      if (server.error) item.appendChild(el('div', 'warn', String(server.error)));
      if (server.state === 'connected') {
        const tools = el('ul', 'note mcp-tools');
        const items = Array.isArray(server.tools) ? server.tools : [];
        if (!items.length) tools.appendChild(el('li', null, 'sin herramientas autorizadas'));
        items.forEach(tool => {
          const description = tool.description ? ' · ' + String(tool.description).slice(0, 180) : '';
          tools.appendChild(el('li', null, String(tool.name) + description));
        });
        item.appendChild(tools);
      }
      box.appendChild(item);
    });
    if (data.error) box.appendChild(el('div', 'warn', String(data.error)));
    $('#mcp-connect').disabled = !data.configured || Boolean(data.enabled);
    $('#mcp-disconnect').disabled = !data.enabled;
    $('#mcp-note').textContent = data.runtime_only
      ? 'Cambio temporal hasta reiniciar. Para persistirlo, edita mcp.enabled en nexus/config.json.'
      : 'Sólo servidores definidos en nexus/config.json; sin credenciales en la web.';
  }

  async function loadMcp(prompt = false) {
    const box = $('#mcp-status');
    if (prompt && !authRole && !token('nexusAdminToken')) {
      const value = window.prompt('Token administrativo:') || '';
      if (!value) return;
      setToken('nexusAdminToken', value);
    }
    try {
      const response = await adminFetch('/api/mcp');
      if (!response.ok) {
        box.textContent = '';
        const message = response.status === 403
          ? 'Acceso administrativo requerido para ver MCP.'
          : await errorMessage(response);
        box.appendChild(el('p', 'note', message));
        return;
      }
      renderMcp(await response.json());
    } catch (_) {
      box.textContent = '';
      box.appendChild(el('p', 'note', 'No se pudo consultar MCP.'));
    }
  }

  async function adminPost(path, payload) {
    let adminToken = token('nexusAdminToken');
    if (!adminToken && !authRole) {
      adminToken = window.prompt('Token administrativo:') || '';
      if (!adminToken) return false;
      setToken('nexusAdminToken', adminToken);
    }
    const response = await apiFetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Nexus-Admin-Token': adminToken || '' },
      body: JSON.stringify(payload || {})
    });
    if (!response.ok) {
      if (response.status === 401 || response.status === 403) {
        setToken('nexusAdminToken', '');
      }
      window.alert(await errorMessage(response));
      return false;
    }
    return true;
  }

  // ---------------------------------------------------------------- acciones
  function exportConversation() {
    const lines = ['# Conversación con Sábado', ''];
    const items = HIST.length ? HIST : [];
    if (!items.length) { window.alert('No hay conversación que exportar.'); return; }
    items.forEach(item => {
      lines.push(item.role === 'user' ? '**Usuario**' : '**Sábado**', '', item.content, '');
    });
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'nexus-conversacion.md';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  }

  function clearConversation() {
    HIST = [];
    saveHistory();
    welcome();
    $('#statusline').textContent = 'Conversación borrada de este navegador.';
  }

  function logout() {
    setToken('nexusUserToken', '');
    setToken('nexusApiToken', '');
    setToken('nexusAdminToken', '');
    $('#statusline').textContent = 'Sesión cerrada: se borraron las claves guardadas en esta pestaña.';
  }

  // ------------------------------------------------------------------ arranque
  initTheme();
  autosize();
  $('#b-theme').addEventListener('click', () => {
    applyTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light');
  });
  $('#b-panel').addEventListener('click', () => {
    setPanel(!document.body.classList.contains('panel-open'));
  });
  $('#scrim').addEventListener('click', () => setPanel(false));
  document.addEventListener('keydown', event => { if (event.key === 'Escape') setPanel(false); });
  $('#q').addEventListener('input', autosize);

  $('#s').addEventListener('click', send);
  $('#stop').addEventListener('click', () => { if (controller) controller.abort(); });
  $('#r').addEventListener('click', clearConversation);
  $('#b-export').addEventListener('click', exportConversation);
  $('#b-logout').addEventListener('click', logout);
  $('#b-eval').addEventListener('click', async () => {
    if (await adminPost('/api/eval', {})) {
      $('#ev').textContent = 'Evaluación iniciada.';
      setTimeout(status, 4000);
    }
  });
  $('#b-train').addEventListener('click', async () => {
    if (await adminPost('/api/train', { additional_steps: 300 })) setTimeout(status, 3000);
  });
  $('#b-cfg').addEventListener('click', async () => {
    const response = await adminFetch('/api/config');
    if (!response.ok) { window.alert(await errorMessage(response)); return; }
    const text = await response.text();
    let pretty = text;
    try { pretty = JSON.stringify(JSON.parse(text), null, 2); } catch (_) { /* texto plano */ }
    const box = $('#ev');
    box.textContent = '';
    box.appendChild(el('pre', 'config', pretty));
  });
  $('#b-mcp').addEventListener('click', () => {
    setPanel(true);
    loadMcp(true);
  });
  $('#mcp-refresh').addEventListener('click', () => loadMcp(true));
  $('#mcp-connect').addEventListener('click', async () => {
    if (await adminPost('/api/mcp', { action: 'connect' })) await loadMcp();
  });
  $('#mcp-disconnect').addEventListener('click', async () => {
    if (await adminPost('/api/mcp', { action: 'disconnect' })) await loadMcp();
  });
  $('#q').addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  });

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('/sw.js').catch(() => { /* sin soporte */ });
    });
  }

  restoreHistory();
  status();
  setInterval(() => { if (!document.hidden) status(); }, 10000);
})();
