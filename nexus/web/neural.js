/* NEXUS · red neuronal 3D de fondo (canvas puro, sin dependencias). */
(() => {
  'use strict';

  const canvas = document.getElementById('neural');
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext('2d', { alpha: true });
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };
  const state = { w: 0, h: 0, dpr: 1, nodes: [], edges: [], glow: null, frame: 0 };

  function makeGlow() {
    const size = 64;
    const sprite = document.createElement('canvas');
    sprite.width = size;
    sprite.height = size;
    const g = sprite.getContext('2d');
    const gradient = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, 'rgba(190, 255, 250, 1)');
    gradient.addColorStop(0.25, 'rgba(94, 234, 212, 0.85)');
    gradient.addColorStop(0.6, 'rgba(94, 234, 212, 0.18)');
    gradient.addColorStop(1, 'rgba(94, 234, 212, 0)');
    g.fillStyle = gradient;
    g.fillRect(0, 0, size, size);
    return sprite;
  }

  function buildNodes() {
    const area = state.w * state.h;
    const count = Math.max(34, Math.min(120, Math.round(area / 26000)));
    const nodes = [];
    for (let i = 0; i < count; i += 1) {
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      const radius = 0.62 + Math.random() * 0.38;
      nodes.push({
        x: Math.sin(phi) * Math.cos(theta) * radius,
        y: Math.cos(phi) * radius,
        z: Math.sin(phi) * Math.sin(theta) * radius,
        phase: Math.random() * Math.PI * 2,
        size: 0.7 + Math.random() * 0.7
      });
    }
    const edges = [];
    for (let i = 0; i < nodes.length; i += 1) {
      for (let j = i + 1; j < nodes.length; j += 1) {
        const a = nodes[i];
        const b = nodes[j];
        const dx = a.x - b.x;
        const dy = a.y - b.y;
        const dz = a.z - b.z;
        const distance = Math.sqrt(dx * dx + dy * dy + dz * dz);
        if (distance < 0.46) edges.push([i, j, distance]);
      }
    }
    state.nodes = nodes;
    state.edges = edges;
  }

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = window.innerWidth;
    const h = window.innerHeight;
    state.dpr = dpr;
    state.w = w;
    state.h = h;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    canvas.style.width = w + 'px';
    canvas.style.height = h + 'px';
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    buildNodes();
    draw(performance.now(), 0);
  }

  function rotate(node, angleY, angleX) {
    const cosY = Math.cos(angleY);
    const sinY = Math.sin(angleY);
    const x1 = node.x * cosY - node.z * sinY;
    const z1 = node.x * sinY + node.z * cosY;
    const cosX = Math.cos(angleX);
    const sinX = Math.sin(angleX);
    const y1 = node.y * cosX - z1 * sinX;
    const z2 = node.y * sinX + z1 * cosX;
    return { x: x1, y: y1, z: z2 };
  }

  function project(point) {
    const scale = Math.min(state.w, state.h) * 0.5;
    const camera = 2.9;
    const perspective = camera / (camera + point.z);
    return {
      x: state.w / 2 + point.x * scale * perspective,
      y: state.h / 2 + point.y * scale * perspective * 0.92,
      depth: (point.z + 1.2) / 2.4,
      scale: perspective
    };
  }

  function draw(now, delta) {
    const reduce = reduceMotion.matches;
    const time = now / 1000;
    const angleY = reduce ? 0.6 : time * 0.16 + pointer.y * 0.5;
    const angleX = reduce ? -0.18 : Math.sin(time * 0.22) * 0.18 + pointer.x * 0.35;

    ctx.clearRect(0, 0, state.w, state.h);

    const projected = state.nodes.map(node => project(rotate(node, angleY, angleX)));

    ctx.lineWidth = 1;
    for (const [i, j, distance] of state.edges) {
      const a = projected[i];
      const b = projected[j];
      const depth = 1 - (a.depth + b.depth) / 2;
      const alpha = Math.max(0, 0.34 - depth * 0.4) * (1 - distance / 0.46);
      if (alpha <= 0.01) continue;
      const pulse = reduce ? 1 : 0.75 + 0.25 * Math.sin(time * 2 + i * 0.35);
      ctx.strokeStyle = 'rgba(94, 234, 212, ' + (alpha * pulse).toFixed(3) + ')';
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    }

    state.nodes.forEach((node, index) => {
      const point = projected[index];
      const glow = Math.max(0, 1 - point.depth);
      const radius = (1.6 + node.size * 1.6) * point.scale * (0.75 + glow * 0.9);
      if (radius <= 0.2) return;
      if (state.glow) {
        const size = radius * 9;
        ctx.globalAlpha = 0.24 + glow * 0.5;
        ctx.drawImage(state.glow, point.x - size / 2, point.y - size / 2, size, size);
        ctx.globalAlpha = 1;
      }
      ctx.fillStyle = 'rgba(226, 255, 252, ' + (0.35 + glow * 0.6).toFixed(3) + ')';
      ctx.beginPath();
      ctx.arc(point.x, point.y, Math.max(0.6, radius * 0.42), 0, Math.PI * 2);
      ctx.fill();
      if (!reduce && glow > 0.55) {
        const ring = (time * 0.9 + node.phase) % 1;
        ctx.strokeStyle = 'rgba(129, 140, 248, ' + (0.28 * (1 - ring)).toFixed(3) + ')';
        ctx.beginPath();
        ctx.arc(point.x, point.y, radius * (2 + ring * 9), 0, Math.PI * 2);
        ctx.stroke();
      }
    });

    if (state.glow && !reduce) {
      const sweepY = ((time * 0.06) % 1) * state.h;
      const sweep = ctx.createLinearGradient(0, sweepY - 90, 0, sweepY + 90);
      sweep.addColorStop(0, 'rgba(94, 234, 212, 0)');
      sweep.addColorStop(0.5, 'rgba(94, 234, 212, 0.05)');
      sweep.addColorStop(1, 'rgba(94, 234, 212, 0)');
      ctx.fillStyle = sweep;
      ctx.fillRect(0, sweepY - 90, state.w, 180);
    }

    state.frame = delta;
  }

  function loop(now) {
    state.frame = requestAnimationFrame(loop);
    if (document.hidden) return;
    if (now - state.last < 33) return;
    state.last = now;
    pointer.x += (pointer.tx - pointer.x) * 0.06;
    pointer.y += (pointer.ty - pointer.y) * 0.06;
    draw(now, now - state.last);
  }

  function onPointer(event) {
    const touch = event.touches && event.touches[0];
    const x = touch ? touch.clientX : event.clientX;
    const y = touch ? touch.clientY : event.clientY;
    if (typeof x !== 'number' || typeof y !== 'number') return;
    pointer.tx = (x / window.innerWidth - 0.5) * 2;
    pointer.ty = (y / window.innerHeight - 0.5) * 2;
  }

  state.glow = makeGlow();
  resize();
  window.addEventListener('resize', resize, { passive: true });
  window.addEventListener('pointermove', onPointer, { passive: true });
  window.addEventListener('touchmove', onPointer, { passive: true });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) state.last = 0;
  });

  if (reduceMotion.matches) {
    draw(performance.now(), 0);
    reduceMotion.addEventListener('change', () => draw(performance.now(), 0));
  } else {
    state.frame = requestAnimationFrame(loop);
  }
})();
