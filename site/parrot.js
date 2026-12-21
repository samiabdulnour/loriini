/* A rainbow lorikeet crosses the page from right to left, then again
   every so often. Drawn here, in the page's thin ink line and the
   lorikeet's own colours; nothing is fetched. It sits above the page and
   takes no clicks. Left out where the reader asks for less motion. */
(function () {
  if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var NS = 'http://www.w3.org/2000/svg';
  var INK = '#1f1f1d', BLUE = '#1846d6', GREEN = '#12a84a', YELLOW = '#ffd21e', ORANGE = '#ff8a1f', RED = '#f0301e';
  function el(name, attrs, parent) {
    var n = document.createElementNS(NS, name);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  var svg = el('svg', { viewBox: '0 0 220 150', 'aria-hidden': 'true' });
  var s = svg.style;
  s.position = 'fixed'; s.left = '0'; s.top = '0'; s.zIndex = '50';
  s.pointerEvents = 'none'; s.overflow = 'visible'; s.willChange = 'transform'; s.visibility = 'hidden';
  var line = { stroke: INK, 'stroke-width': 1.2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' };
  function shape(d, fill, parent) {
    var a = { d: d, fill: fill };
    for (var k in line) a[k] = line[k];
    return el('path', a, parent || bird);
  }
  var bird = el('g', {}, svg);
  var far = el('g', {}, bird);                       /* the wing behind the body */
  shape('M96 78 C88 52 96 30 122 12 C124 36 120 58 112 78 Z', '#0e8f3e', far);
  shape('M118 80 L204 96 L206 101 L160 97 L198 108 L150 100 L122 92 Z', GREEN);            /* tail */
  shape('M52 74 C60 62 86 60 112 68 C128 73 134 82 126 90 C108 100 74 102 56 92 Z', GREEN); /* body */
  shape('M54 90 C52 82 54 76 60 72 C70 78 82 92 84 99 C72 100 62 97 54 90 Z', ORANGE);      /* breast */
  shape('M60 72 C64 68 70 66 76 66 C74 72 70 76 64 78 Z', YELLOW);                          /* collar */
  shape('M30 76 C30 62 42 54 54 58 C64 62 68 70 62 80 C56 88 44 90 36 86 Z', BLUE);         /* head */
  shape('M32 72 C22 72 18 80 20 90 C26 88 32 84 36 80 Z', RED);                             /* beak */
  el('circle', { cx: 42, cy: 70, r: 2.6, fill: RED, stroke: INK, 'stroke-width': 1 }, bird);
  el('circle', { cx: 42, cy: 70, r: 1, fill: INK }, bird);
  var near = el('g', {}, bird);                      /* the wing in front */
  shape('M84 76 C74 46 84 20 114 2 C118 16 116 30 110 42 C122 36 130 34 136 36 C132 52 122 68 108 80 Z', GREEN, near);
  shape('M90 70 C86 52 92 34 108 20 C108 34 104 50 98 70 Z', YELLOW, near);
  function attach() { document.body.appendChild(svg); }
  if (document.body) attach(); else document.addEventListener('DOMContentLoaded', attach);

  var t0 = 0, y0 = 0, w = 0, span = 0, gone = true;
  function start(now) {
    var vw = window.innerWidth, vh = window.innerHeight;
    w = Math.max(110, Math.min(240, vw * 0.13));
    svg.setAttribute('width', w); svg.setAttribute('height', w * 150 / 220);
    span = Math.max(6500, vw * 5.2);                 /* about the same speed on any window */
    y0 = vh * (0.16 + Math.random() * 0.42);
    t0 = now; gone = false; s.visibility = 'visible';
  }
  function frame(now) {
    if (gone) { requestAnimationFrame(frame); return; }
    var vw = window.innerWidth, k = (now - t0) / span;
    if (k >= 1) {
      gone = true; s.visibility = 'hidden';
      setTimeout(function () { requestAnimationFrame(start); }, 14000 + Math.random() * 9000);
      requestAnimationFrame(frame); return;
    }
    var beat = (now - t0) / 1000 * 2 * Math.PI * 3.6;
    var flap = Math.cos(beat);                        /* 1 = wings up, -1 = wings down */
    var x = vw + w * 0.2 - k * (vw + w * 1.4);
    var y = y0 + Math.sin(k * Math.PI * 2.3) * w * 0.28 - flap * w * 0.035;
    svg.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)';
    var sy = 0.12 + 0.88 * flap;
    near.setAttribute('transform', 'translate(0 78) scale(1 ' + sy.toFixed(3) + ') translate(0 -78)');
    far.setAttribute('transform', 'translate(0 78) scale(1 ' + (sy * 0.92).toFixed(3) + ') translate(0 -78)');
    requestAnimationFrame(frame);
  }
  setTimeout(function () { requestAnimationFrame(function (n) { start(n); requestAnimationFrame(frame); }); }, 900);
})();
