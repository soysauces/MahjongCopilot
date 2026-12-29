/*
 * Mahjong Copilot in-game HUD overlay.
 *
 * Injected into the Majsoul page by the browser controller. It is intentionally
 * dependency free and idempotent: evaluating it multiple times keeps a single
 * `window.__mcOverlay` instance.
 *
 * API (all coordinates are in viewport pixels of the injected canvas):
 *   window.__mcOverlay.start(width, height)
 *   window.__mcOverlay.stop()
 *   window.__mcOverlay.showGuide({ text, subtitle, options: [[label, percentLabel], ...] })
 *   window.__mcOverlay.clearGuide()
 *   window.__mcOverlay.setStatus(text)
 */
(() => {
  const KEY = '__mcOverlay';
  if (window[KEY]) return;

  const CANVAS_ID = 'mc-overlay-canvas';
  let canvas = null;
  let guideRect = null;
  let statusRect = null;

  function getCanvas() {
    if (canvas && canvas.isConnected) return canvas;
    canvas = document.getElementById(CANVAS_ID);
    if (!canvas) guideRect = null;
    return canvas;
  }

  function context() {
    const c = getCanvas();
    if (!c || !c.getContext) return null;
    return c.getContext('2d');
  }

  function clearRect(ctx, rect) {
    if (!rect) return;
    ctx.clearRect(rect.x, rect.y, rect.w, rect.h);
  }

  function start(width, height) {
    const old = document.getElementById(CANVAS_ID);
    if (old) old.remove();
    const c = document.createElement('canvas');
    c.id = CANVAS_ID;
    c.width = width;
    c.height = height;
    c.style.position = 'fixed';
    c.style.left = '0';
    c.style.top = '0';
    c.style.zIndex = '2147483647';
    c.style.pointerEvents = 'none';
    document.body.appendChild(c);
    canvas = c;
    guideRect = null;
    statusRect = null;
  }

  function stop() {
    const c = document.getElementById(CANVAS_ID);
    if (c) c.remove();
    canvas = null;
    guideRect = null;
    statusRect = null;
  }

  function guideMetrics(w, h) {
    const fontSize = Math.trunc(h / 45);
    return {
      fontSize,
      lineSpace: Math.trunc(h / 45 / 2),
      minBoxWidth: fontSize * 15,
      boxTop: Math.trunc(h * 0.44),
      boxLeft: Math.trunc(w * 0.14),
    };
  }

  function clearGuide() {
    const ctx = context();
    if (!ctx) return;
    clearRect(ctx, guideRect);
    guideRect = null;
  }

  function showGuide(payload) {
    const ctx = context();
    if (!ctx) return;
    const text = payload && payload.text ? String(payload.text) : '';
    const subtitle = payload && payload.subtitle ? String(payload.subtitle) : '';
    const options = payload && Array.isArray(payload.options) ? payload.options : [];
    const w = canvas.width;
    const h = canvas.height;
    const m = guideMetrics(w, h);
    const fs = m.fontSize;
    const ls = m.lineSpace;

    // erase previous box (it may have been larger than the new one)
    clearRect(ctx, guideRect);
    guideRect = null;

    ctx.font = `${fs * 2}px Arial`;
    const firstWidth = ctx.measureText(text).width;
    const boxWidth = Math.min(w - m.boxLeft, Math.max(firstWidth + fs * 2, m.minBoxWidth));
    const optionLines = options.length;
    const boxHeight =
      ls * 2 + fs * 2 + ls * 4 + (fs + ls) * (1 + optionLines) + ls * 2;

    ctx.fillStyle = 'rgba(0, 0, 0, 0.5)';
    ctx.fillRect(m.boxLeft, m.boxTop, boxWidth, boxHeight);

    ctx.fillStyle = '#FFFFFF';
    ctx.textBaseline = 'top';
    ctx.font = `${fs * 2}px Arial`;
    ctx.fillText(text, m.boxLeft + fs, m.boxTop + ls * 2);

    let y = m.boxTop + fs * 2 + ls * 4;
    ctx.font = `${fs}px Arial`;
    ctx.fillText(subtitle, m.boxLeft + fs * 2, y);
    y += fs + ls;
    for (const option of options) {
      const label = String(option[0]);
      const percent = String(option[1]);
      ctx.fillText(label, m.boxLeft + fs * 2, y);
      ctx.fillText(percent, m.boxLeft + fs * 11, y);
      y += fs + ls;
    }
    guideRect = { x: m.boxLeft, y: m.boxTop, w: boxWidth, h: boxHeight };
  }

  function setStatus(text) {
    const ctx = context();
    if (!ctx) return;
    const w = canvas.width;
    const h = canvas.height;
    clearRect(ctx, statusRect);
    statusRect = null;

    const fontSize = Math.trunc(h / 48);
    const boxLeft = 0;
    const boxTop = 0.885;
    const boxWidth = 0.115;
    const boxHeight = 1 - boxTop;
    const x = w * boxLeft;
    const y = h * boxTop;
    const bw = Math.max(w * boxWidth, fontSize * 9);
    const lines = text ? String(text).split('\n') : [];
    const lineHeight = fontSize * 1.2;
    const bh = Math.max(h * boxHeight, fontSize * 0.5 + lineHeight * Math.max(lines.length, 1) + fontSize * 0.3);

    ctx.fillStyle = 'rgba(0, 0, 0, 0.2)';
    ctx.fillRect(x, y, bw, bh);
    statusRect = { x, y, w: bw, h: bh };
    if (!lines.length) return;

    ctx.fillStyle = '#FFFFFF';
    ctx.textBaseline = 'top';
    ctx.font = `${fontSize}px Arial`;
    const textX = x + fontSize * 0.25;
    const startY = y + fontSize * 0.5;
    lines.forEach((line, index) => {
      ctx.fillText(line, textX, startY + lineHeight * index);
    });
  }

  window[KEY] = { start, stop, showGuide, clearGuide, setStatus };
})();
