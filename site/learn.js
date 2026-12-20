/* Learn: the manual's search, its films, the window tour, the Windows/Mac
   tabs and the contents that follow the reader. Talks to nothing. */
(function () {
  "use strict";

  var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function clock(s) {
    s = Math.max(0, Math.round(s));
    return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  }

  /* ---- Films: a video whose steps are its chapters. ---- */
  var films = [];
  document.querySelectorAll("[data-film]").forEach(function (fig) {
    var video = fig.querySelector("video");
    var frame = fig.querySelector(".film-frame");
    var steps = Array.prototype.slice.call(fig.querySelectorAll(".film-steps li[data-t]"));
    var times = steps.map(function (li) { return parseFloat(li.getAttribute("data-t")) || 0; });
    var film = { fig: fig, video: video, held: false, seen: false };
    films.push(film);

    steps.forEach(function (li, i) {
      var t = document.createElement("span");
      t.className = "t";
      t.textContent = clock(times[i]);
      li.insertBefore(t, li.firstChild);
      li.setAttribute("tabindex", "0");
      li.setAttribute("role", "button");
      function go() { seek(film, times[i], true); }
      li.addEventListener("click", go);
      li.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    });

    var bar = document.createElement("div");
    bar.className = "bar";
    var fill = document.createElement("i");
    bar.appendChild(fill);
    frame.appendChild(bar);
    var ctl = document.createElement("div");
    ctl.className = "ctl";
    var play = document.createElement("button");
    play.type = "button";
    play.textContent = "Play";
    var speed = document.createElement("button");
    speed.type = "button";
    speed.textContent = "1×";
    speed.setAttribute("aria-label", "Playback speed");
    ctl.appendChild(play);
    ctl.appendChild(speed);
    frame.appendChild(ctl);
    frame.classList.add("paused");

    function ticks() {
      if (!video.duration || bar.querySelector("b")) return;
      times.forEach(function (t) {
        if (t <= 0) return;
        var b = document.createElement("b");
        b.style.left = (100 * t / video.duration) + "%";
        bar.appendChild(b);
      });
    }
    video.addEventListener("loadedmetadata", ticks);
    video.addEventListener("timeupdate", function () {
      if (video.duration) fill.style.width = (100 * video.currentTime / video.duration) + "%";
      var at = 0;
      for (var i = 0; i < times.length; i++) if (video.currentTime + 0.05 >= times[i]) at = i;
      steps.forEach(function (li, i) { li.classList.toggle("on", i === at); });
    });
    video.addEventListener("play", function () { frame.classList.remove("paused"); play.textContent = "Pause"; });
    video.addEventListener("pause", function () { frame.classList.add("paused"); play.textContent = "Play"; });
    video.addEventListener("ended", function () { video.currentTime = 0; video.play().catch(function () {}); });

    function toggle() {
      if (video.paused) { film.held = false; start(film); }
      else { film.held = true; video.pause(); }
    }
    video.addEventListener("click", toggle);
    play.addEventListener("click", function (e) { e.stopPropagation(); toggle(); });
    speed.addEventListener("click", function (e) {
      e.stopPropagation();
      var next = video.playbackRate >= 2 ? 1 : video.playbackRate >= 1.5 ? 2 : 1.5;
      video.playbackRate = next;
      speed.textContent = next + "×";
    });
    bar.addEventListener("click", function (e) {
      e.stopPropagation();
      var r = bar.getBoundingClientRect();
      if (!video.duration) { start(film); return; }
      seek(film, video.duration * (e.clientX - r.left) / r.width, true);
    });
  });

  function start(film) {
    var v = film.video;
    if (v.preload !== "auto") v.preload = "auto";
    var p = v.play();
    if (p && p.catch) p.catch(function () {});
  }
  function seek(film, t, playing) {
    var v = film.video;
    film.held = false;
    if (v.readyState < 1) {
      v.preload = "auto";
      v.addEventListener("loadedmetadata", function once() { v.removeEventListener("loadedmetadata", once); v.currentTime = t; if (playing) start(film); });
      v.load();
    } else {
      v.currentTime = t;
      if (playing) start(film);
    }
  }

  /* Films play while they are on screen, silent, unless paused by hand;
     the short loops too. Nothing moves by itself for a reader who asked. */
  var loops = Array.prototype.slice.call(document.querySelectorAll("video[data-auto]"));
  if ("IntersectionObserver" in window && !still) {
    var watch = new IntersectionObserver(function (seen) {
      seen.forEach(function (e) {
        var film = films.find(function (f) { return f.video === e.target; });
        if (e.isIntersecting) {
          if (film) { if (!film.held) start(film); }
          else { e.target.preload = "auto"; var p = e.target.play(); if (p && p.catch) p.catch(function () {}); }
        } else {
          e.target.pause();
        }
      });
    }, { threshold: 0.55 });
    films.forEach(function (f) { watch.observe(f.video); });
    loops.forEach(function (v) { watch.observe(v); });
  } else {
    loops.forEach(function (v) { v.controls = true; });
  }

  /* ---- Windows or Mac. ---- */
  document.querySelectorAll("[data-tabs]").forEach(function (box) {
    var tabs = box.querySelectorAll('[role="tab"]');
    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () { pick(box, tab); });
    });
    if (/Mac/.test(navigator.platform || navigator.userAgent)) pick(box, tabs[1]);
  });
  function pick(box, tab) {
    box.querySelectorAll('[role="tab"]').forEach(function (t) {
      var on = t === tab;
      t.setAttribute("aria-selected", on ? "true" : "false");
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
  }

  /* ---- The window, part by part. ---- */
  document.querySelectorAll("[data-tour]").forEach(function (tour) {
    var spots = tour.querySelectorAll(".spot");
    var notes = tour.querySelectorAll(".tour-notes li");
    function show(id, scroll) {
      spots.forEach(function (s) { s.classList.toggle("on", s.getAttribute("data-for") === id); });
      notes.forEach(function (n) {
        var on = n.id === id;
        n.classList.toggle("on", on);
        if (on && scroll) {
          var list = n.parentNode;
          if (list.scrollHeight > list.clientHeight) list.scrollTop = n.offsetTop - list.offsetTop - 8;
        }
      });
    }
    spots.forEach(function (s) {
      s.addEventListener("click", function () { show(s.getAttribute("data-for"), true); });
      s.addEventListener("mouseenter", function () { show(s.getAttribute("data-for"), true); });
    });
    notes.forEach(function (n) {
      n.addEventListener("mouseenter", function () { show(n.id, false); });
      n.addEventListener("click", function () { show(n.id, false); });
    });
  });

  /* ---- The contents follow the reader. ---- */
  var links = Array.prototype.slice.call(document.querySelectorAll(".toc a"));
  var marked = links.map(function (a) { return document.getElementById(a.getAttribute("href").slice(1)); });
  function follow() {
    var at = -1, edge = window.innerHeight * 0.3;
    marked.forEach(function (el, i) { if (el && el.getBoundingClientRect().top < edge) at = i; });
    links.forEach(function (a, i) { a.classList.toggle("here", i === at); });
  }
  window.addEventListener("scroll", follow, { passive: true });
  follow();

  /* ---- Search. Every heading, setting, step, tour note and question is
     an entry, read from the page itself, so the index never falls out of
     step with what the page says. ---- */
  var input = document.getElementById("find");
  var list = document.getElementById("found");
  var entries = [];

  function chapterOf(el) {
    var c = el.closest(".chapter");
    var h = c && c.querySelector("h2");
    return h ? h.textContent.trim() : "";
  }
  function text(el) { return el ? el.textContent.replace(/\s+/g, " ").trim() : ""; }
  function add(el, title, body, kind, extra) {
    entries.push({
      el: el, title: title, body: body, kind: kind, where: chapterOf(el),
      words: (title + " " + (extra || "") + " " + (el.getAttribute("data-s") || "")).toLowerCase(),
      all: (title + " " + body + " " + (extra || "") + " " + (el.getAttribute("data-s") || "")).toLowerCase()
    });
  }
  document.querySelectorAll(".chapter").forEach(function (c) {
    var h = c.querySelector("h2");
    var p = c.querySelector("p");
    add(c, text(h), text(p), "chapter");
  });
  document.querySelectorAll(".chapter h3[id], .page-ref, .example").forEach(function (h) {
    var head = h.matches("h3") ? h : h.querySelector("h3");
    var body = h.matches("h3") ? text(h.nextElementSibling) : text(h.querySelector("p, dl, ol"));
    add(h, text(head), body, "section");
  });
  document.querySelectorAll(".opts dt").forEach(function (dt) {
    add(dt, text(dt), text(dt.nextElementSibling), "setting");
  });
  document.querySelectorAll(".tour-notes li").forEach(function (li) {
    var strong = li.querySelector("strong");
    add(li, text(strong).replace(/\.$/, ""), text(li).replace(text(strong), "").trim(), "window");
  });
  document.querySelectorAll(".faq details").forEach(function (d) {
    add(d, text(d.querySelector("summary")), text(d.querySelector("p")), "problem");
  });
  document.querySelectorAll(".film-steps li[data-t]").forEach(function (li) {
    var fig = li.closest(".film");
    var name = text(fig.closest(".chapter").querySelector("h2"));
    add(li, li.lastChild ? li.lastChild.textContent.trim() : text(li), "A step in the " + name.toLowerCase() + " film", "step");
  });
  document.querySelectorAll(".steps li").forEach(function (li) {
    if (li.closest(".film")) return;
    var strong = li.querySelector("strong");
    if (!strong) return;
    add(li, text(strong).replace(/\.$/, ""), text(li).replace(text(strong), "").trim(), "step");
  });

  var STOP = { the: 1, a: 1, an: 1, is: 1, are: 1, to: 1, of: 1, in: 1, on: 1, and: 1, or: 1, my: 1, i: 1, it: 1, how: 1, do: 1, does: 1, what: 1, why: 1, can: 1, with: 1, for: 1, be: 1, not: 0, no: 0 };
  function stem(w) {
    if (w.length > 4 && /ies$/.test(w)) return w.slice(0, -3) + "y";
    if (w.length > 5 && /ing$/.test(w)) return w.slice(0, -3);
    if (w.length > 4 && /ed$/.test(w)) return w.slice(0, -2);
    if (w.length > 3 && /s$/.test(w) && !/ss$/.test(w)) return w.slice(0, -1);
    return w;
  }
  function tokens(q) {
    return q.toLowerCase().replace(/[^a-z0-9_:\- ]+/g, " ").split(/\s+/).filter(function (w) { return w && !STOP[w]; }).map(stem);
  }
  var KIND = { problem: 1.25, setting: 1.1, section: 1.05, chapter: 1, window: 1, step: 0.8 };
  function score(e, toks) {
    var s = 0, hit = 0;
    toks.forEach(function (t) {
      var r = new RegExp("(^|[^a-z0-9])" + t.replace(/[-]/g, "\\-"));
      if (r.test(e.title.toLowerCase())) { s += 9; hit++; }
      else if (r.test(e.words)) { s += 6; hit++; }
      else if (r.test(e.all)) { s += 2.5; hit++; }
      else if (t.length > 3 && e.all.indexOf(t) >= 0) { s += 1; hit++; }
    });
    if (!hit) return 0;
    var share = hit / toks.length;
    if (share < 0.5) return 0;
    return s * share * share * (KIND[e.kind] || 1);
  }
  function esc(s) { return s.replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function mark(s, toks) {
    var out = esc(s);
    toks.forEach(function (t) {
      if (t.length < 2) return;
      out = out.replace(new RegExp("(^|[^a-z0-9>])(" + t.replace(/[-]/g, "\\-") + "[a-z]*)", "gi"), "$1<mark>$2</mark>");
    });
    return out;
  }
  function bit(body, toks) {
    if (!body) return "";
    var low = body.toLowerCase(), at = -1;
    toks.some(function (t) { at = low.indexOf(t); return at >= 0; });
    var from = Math.max(0, at - 50);
    var piece = body.slice(from, from + 150);
    return (from > 0 ? "…" : "") + piece + (from + 150 < body.length ? "…" : "");
  }

  var shown = [], sel = -1;
  function search(q) {
    var toks = tokens(q);
    list.innerHTML = "";
    shown = [];
    sel = -1;
    if (!toks.length) { list.hidden = true; input.setAttribute("aria-expanded", "false"); return; }
    shown = entries.map(function (e) { return { e: e, s: score(e, toks) }; })
      .filter(function (r) { return r.s > 0; })
      .sort(function (a, b) { return b.s - a.s; })
      .slice(0, 9);
    if (!shown.length) {
      var li = document.createElement("li");
      li.className = "none";
      li.innerHTML = "Nothing found. Write to <a href=\"mailto:hi@loriini.app\">hi@loriini.app</a> and we will add it here.";
      list.appendChild(li);
    }
    shown.forEach(function (r, i) {
      var li = document.createElement("li");
      li.setAttribute("role", "option");
      li.id = "found-" + i;
      var kind = { problem: "Troubleshooting", setting: "Setting", step: "Step", window: "The window", section: "", chapter: "" }[r.e.kind];
      var where = [r.e.where, kind].filter(Boolean).filter(function (x, j, a) { return a.indexOf(x) === j; }).join(" · ");
      li.innerHTML = "<span class=\"where\">" + esc(where) + "</span><span class=\"what\">" + mark(r.e.title, toks) + "</span><span class=\"bit\">" + mark(bit(r.e.body, toks), toks) + "</span>";
      li.addEventListener("mousedown", function (ev) { ev.preventDefault(); go(r.e); });
      list.appendChild(li);
    });
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }
  function choose(i) {
    var items = list.querySelectorAll('[role="option"]');
    if (!items.length) return;
    sel = (i + items.length) % items.length;
    items.forEach(function (li, j) { li.setAttribute("aria-selected", j === sel ? "true" : "false"); });
    input.setAttribute("aria-activedescendant", items[sel].id);
    items[sel].scrollIntoView({ block: "nearest" });
  }
  function go(e) {
    var el = e.el;
    var d = el.closest("details");
    if (d) d.open = true;
    if (el.matches("details")) el.open = true;
    var panel = el.closest('[role="tabpanel"]');
    if (panel && panel.hidden) {
      var box = panel.closest("[data-tabs]");
      pick(box, box.querySelector('[aria-controls="' + panel.id + '"]'));
    }
    list.hidden = true;
    input.blur();
    var target = el.matches("dt") ? el : el;
    target.scrollIntoView({ behavior: still ? "auto" : "smooth", block: el.matches(".chapter") ? "start" : "center" });
    var lit = el.matches("dt") ? [el, el.nextElementSibling] : [el];
    lit.forEach(function (x) { x.classList.remove("lit"); void x.offsetWidth; x.classList.add("lit"); });
    if (el.matches(".film-steps li")) el.click();
    if (el.matches(".tour-notes li")) el.click();
  }

  if (input) {
    input.addEventListener("input", function () { search(input.value); });
    input.addEventListener("focus", function () { if (input.value) search(input.value); });
    input.addEventListener("blur", function () { setTimeout(function () { list.hidden = true; }, 120); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); choose(sel + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); choose(sel - 1); }
      else if (e.key === "Enter") { e.preventDefault(); if (shown.length) go(shown[Math.max(sel, 0)].e); }
      else if (e.key === "Escape") { list.hidden = true; input.value = ""; }
    });
    input.form.addEventListener("submit", function (e) { e.preventDefault(); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "/" && document.activeElement !== input && !/input|textarea/i.test((document.activeElement || {}).tagName || "")) {
        e.preventDefault();
        input.focus();
      }
    });
    function fromHash() {
      var m = /^#q=(.*)$/.exec(location.hash);
      if (!m) return;
      input.value = decodeURIComponent(m[1].replace(/\+/g, " "));
      input.focus();
      search(input.value);
      history.replaceState(null, "", location.pathname);
    }
    window.addEventListener("hashchange", fromHash);
    fromHash();
  }
})();
