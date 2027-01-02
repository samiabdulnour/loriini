/* A rainbow lorikeet flies across the page from right to left, then again
   every so often. The three drawings in parrot.webp (wing half up, wing
   up, wing down; feet tucked away) are leant forward into flight and shown
   in turn as a quick wing beat. It is small, keeps to the upper part of the
   window, sits above the page and takes no clicks. Left out where the reader asks for less
   motion. */
(function () {
  if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var bird = document.createElement('div');
  var s = bird.style;
  s.position = 'fixed'; s.left = '0'; s.top = '0'; s.zIndex = '50';
  s.pointerEvents = 'none'; s.willChange = 'transform'; s.visibility = 'hidden';
  s.backgroundImage = 'url(parrot.webp?v=2)'; s.backgroundRepeat = 'no-repeat';
  s.backgroundSize = '300% 100%'; s.imageRendering = 'pixelated';
  bird.setAttribute('aria-hidden', 'true');
  function attach() { document.body.appendChild(bird); }
  if (document.body) attach(); else document.addEventListener('DOMContentLoaded', attach);

  var BEAT = [1, 0, 2, 0];                            /* wing up, half, down, half */
  var LEAN = -48;                                     /* the drawing sits upright: lean it forward into flight */
  var t0 = 0, y0 = 0, w = 0, span = 0, gone = true, shown = -1, sway = 0, py = 0;
  function start(now) {
    var vw = window.innerWidth, vh = window.innerHeight;
    w = Math.max(84, Math.min(170, vw * 0.1));
    s.width = w + 'px'; s.height = (w * 606 / 480) + 'px';
    span = Math.max(3200, vw * 2.9);                 /* about the same speed on any window */
    y0 = vh * (0.08 + Math.random() * 0.3);
    sway = Math.random() * 6.28;
    t0 = now; gone = false; py = 0; s.visibility = 'visible';
  }
  function frame(now) {
    if (gone) { requestAnimationFrame(frame); return; }
    var vw = window.innerWidth, t = now - t0, k = t / span;
    if (k >= 1) {
      gone = true; s.visibility = 'hidden';
      setTimeout(function () { requestAnimationFrame(start); }, 20000 + Math.random() * 15000);
      requestAnimationFrame(frame); return;
    }
    var beat = t / 75, step = Math.floor(beat) % 4, f = BEAT[step];
    if (f !== shown) { s.backgroundPosition = (f * 50) + '% 0'; shown = f; }
    /* a long shallow wave for the path, and a small rise on every down stroke */
    var x = vw + w * 0.4 - k * (vw + w * 1.8);
    var y = y0 + Math.sin(k * Math.PI * 1.6 + sway) * w * 0.4 - Math.cos(beat * Math.PI / 2) * w * 0.045;
    var wave = Math.cos(k * Math.PI * 1.6 + sway) * Math.PI * 1.6 * w * 0.4 / (vw + w * 1.8);   /* slope of the path */
    var tilt = LEAN - Math.atan(wave) * 57.3 * 1.5;   /* nose down on the way down, up on the way up */
    s.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px) rotate(' + tilt.toFixed(1) + 'deg)';
    requestAnimationFrame(frame);
  }
  var img = new Image();
  img.onload = function () {
    setTimeout(function () { requestAnimationFrame(function (n) { start(n); requestAnimationFrame(frame); }); }, 700);
  };
  img.src = 'parrot.webp?v=2';
})();
