/* A rainbow lorikeet crosses the page from right to left, then again
   every so often. The three drawings in parrot.webp (wing half up, wing
   up, wing folded) are shown in turn as the wing beat. It sits above the
   page and takes no clicks. Left out where the reader asks for less
   motion. */
(function () {
  if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var bird = document.createElement('div');
  var s = bird.style;
  s.position = 'fixed'; s.left = '0'; s.top = '0'; s.zIndex = '50';
  s.pointerEvents = 'none'; s.willChange = 'transform'; s.visibility = 'hidden';
  s.backgroundImage = 'url(parrot.webp?v=1)'; s.backgroundRepeat = 'no-repeat';
  s.backgroundSize = '300% 100%'; s.imageRendering = 'pixelated';
  bird.setAttribute('aria-hidden', 'true');
  function attach() { document.body.appendChild(bird); }
  if (document.body) attach(); else document.addEventListener('DOMContentLoaded', attach);

  var BEAT = [1, 0, 2, 0];                            /* up, half, folded, half */
  var t0 = 0, y0 = 0, w = 0, span = 0, gone = true, shown = -1;
  function start(now) {
    var vw = window.innerWidth, vh = window.innerHeight;
    w = Math.max(110, Math.min(240, vw * 0.13));
    s.width = w + 'px'; s.height = (w * 606 / 480) + 'px';
    span = Math.max(6500, vw * 5.2);                 /* about the same speed on any window */
    y0 = vh * (0.12 + Math.random() * 0.4);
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
    var step = Math.floor((now - t0) / 110) % 4, f = BEAT[step];
    if (f !== shown) { s.backgroundPosition = (f * 50) + '% 0'; shown = f; }
    var lift = step === 2 ? 0.03 : step === 0 ? -0.03 : 0;   /* it rises as the wing comes down */
    var x = vw + w * 0.2 - k * (vw + w * 1.4);
    var y = y0 + Math.sin(k * Math.PI * 2.3) * w * 0.28 - lift * w;
    s.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)';
    requestAnimationFrame(frame);
  }
  var img = new Image();
  img.onload = function () {
    setTimeout(function () { requestAnimationFrame(function (n) { start(n); requestAnimationFrame(frame); }); }, 700);
  };
  img.src = 'parrot.webp?v=1';
})();
