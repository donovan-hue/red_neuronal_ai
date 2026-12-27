/* Sábado · avatar conversacional real (SSE contra /api/chat). */
(() => {
  'use strict';

  const $ = selector => document.querySelector(selector);
  const SUGGESTIONS = [
    'Calcula 84 * 126 y dime el resultado',
    '¿Cuántos km recorre un tren a 90 km/h en 4 h?',
    'Halla el mcd de 84 y 126',
    'Busca en el corpus quién es Sancho Panza'
  ];
  let history = [];
  let busy = false;
  let controller = null;
  let lastQuestion = '';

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
    try { value ? sessionStorage.setItem(key, value) : sessionStorage.removeItem(key); } catch (_) { /* sin almacenamiento */ }
  }

  function setState(text, talking) {
    $('#stateText').textContent = text;
    const halo = $('#avatarHalo');
    halo.classList.toggle('talking', Boolean(talking));
  }

  function addMessage(role, text) {
    const row = el('div', 'row ' + (role === 'user' ? 'user' : 'assistant'));
    const avatar = el('img', 'mini-avatar');
    avatar.src = '/nexus-avatar.svg';
    avatar.alt = role === 'user' ? 'Tú' : 'Sábado';
    avatar.width = 31;
    avatar.height = 31;
    const bubble = el('div', 'bubble', text);
    const time = el('div', 'time', new Date().toLocaleTimeString('es-MX', { hour: '2-digit', minute: '2-digit' }));
    row.append(role === 'user' ? bubble : avatar, role === 'user' ? avatar : bubble);
    row.appendChild(time);
    $('#messages').appendChild(row);
    $('#messages').scrollTop = $('#messages').scrollHeight;
    return bubble;
  }

  function setBusy(value) {
    busy = value;
    $('#sendButton').disabled = value;
    $('#stopButton').disabled = !value;
    if (!value) setState('Disponible para conversar', false);
  }

  async function apiFetch(url, options = {}) {
    const perform = bearer => {
      const headers = new Headers(options.headers || {});
      if (bearer) headers.set('Authorization', 'Bearer ' + bearer);
      return fetch(url, { ...options, headers });
    };
    let response = await perform(token('nexusUserToken'));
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

  async function send(text) {
    const question = (text || $('#q').value || '').trim();
    if (!question || busy) return;
    $('#q').value = '';
    lastQuestion = question;
    $('#retryButton').disabled = true;
    setBusy(true);
    addMessage('user', question);
    const bubble = addMessage('assistant', '');
    const body = el('div', null, '');
    bubble.appendChild(body);
    let acc = '';
    controller = new AbortController();
    const payload = { message: question, history: history.slice(-6) };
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
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let done = false;
      for (;;) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buffer += decoder.decode(chunk.value, { stream: true });
        let index;
        while ((index = buffer.indexOf('\n\n')) >= 0) {
          const raw = buffer.slice(0, index).trim();
          buffer = buffer.slice(index + 2);
          if (!raw.startsWith('data:')) continue;
          let event;
          try { event = JSON.parse(raw.slice(5)); } catch (_) { continue; }
          if (event.type === 'start') {
            const engine = event.engine || {};
            const label = engine.local
              ? (engine.params_M ? 'local ' + engine.params_M + 'M' : 'local')
              : engine.kind === 'router' ? 'router' : (engine.provider || 'api');
            $('#metaText').textContent = label;
            $('#modeBadge').textContent = 'MOTOR: ' + label.toUpperCase();
          } else if (event.type === 'tool') {
            setState('Usando ' + (event.tool || 'herramienta') + '…', true);
          } else if (event.type === 'token') {
            acc += event.text || '';
            body.textContent = acc;
            setState('Respondiendo…', true);
            $('#messages').scrollTop = $('#messages').scrollHeight;
          } else if (event.type === 'done') {
            done = true;
            acc = event.answer || acc;
            body.textContent = acc;
            const localDirect = event.verify_ok === null;
            const verification = localDirect ? 'modelo local · sin verificador'
              : event.verify_ok ? '✓ verificado' : '⚠ revisar';
            const voteLabel = localDirect ? 'una muestra'
              : 'votos ' + (event.votes ?? 1) + '/' + (event.k ?? 1);
            const badge = el('div', 'note', verification + ' · ' + voteLabel);
            bubble.appendChild(badge);
            if (Array.isArray(event.sources) && event.sources.length) {
              const box = el('div', 'note');
              box.textContent = 'Fuentes: ' + event.sources
                .map(source => '[' + (source.id || '?') + '] ' + (source.src || '?'))
                .join(' · ');
              bubble.appendChild(box);
            }
            history.push({ role: 'user', content: question },
                         { role: 'assistant', content: acc });
            history = history.slice(-20);
          } else if (event.type === 'error') {
            done = true;
            bubble.appendChild(el('div', 'bubble error', String(event.message || 'error')));
          }
        }
      }
      if (!done) bubble.appendChild(el('div', 'note', 'La conexión terminó antes de completar la respuesta.'));
    } catch (error) {
      if (error.name === 'AbortError') {
        body.textContent = acc;
        bubble.appendChild(el('div', 'note', 'Generación detenida.'));
      } else {
        const errorBubble = el('div', 'bubble error', 'No se pudo completar: ' + (error.message || error));
        bubble.appendChild(errorBubble);
        $('#retryButton').disabled = false;
      }
    } finally {
      controller = null;
      setBusy(false);
    }
  }

  function exportConversation() {
    if (!history.length) { window.alert('No hay conversación que exportar.'); return; }
    const lines = ['# Conversación con Sábado', ''];
    history.forEach(item => {
      lines.push(item.role === 'user' ? '**Usuario**' : '**Sábado**', '', item.content, '');
    });
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'nexus-avatar.md';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  }

  function reset() {
    history = [];
    $('#messages').textContent = '';
    addMessage('assistant', 'Hola. Soy Sábado. Pregúntame algo o usa una sugerencia.');
    $('#retryButton').disabled = true;
    setState('Disponible para conversar', false);
  }

  $('#suggestions').append(...SUGGESTIONS.map(text => {
    const button = el('button', null, text);
    button.type = 'button';
    button.addEventListener('click', () => send(text));
    return button;
  }));
  $('#composer').addEventListener('submit', event => {
    event.preventDefault();
    send();
  });
  $('#stopButton').addEventListener('click', () => { if (controller) controller.abort(); });
  $('#retryButton').addEventListener('click', () => { if (lastQuestion) send(lastQuestion); });
  $('#resetButton').addEventListener('click', reset);
  $('#exportButton').addEventListener('click', exportConversation);
  $('#logoutButton').addEventListener('click', () => {
    setToken('nexusUserToken', '');
    setToken('nexusApiToken', '');
    setToken('nexusAdminToken', '');
    $('#metaText').textContent = 'Sesión cerrada';
  });

  reset();
})();
