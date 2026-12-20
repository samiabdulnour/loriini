/* The account page (account.html, D249).

   It talks to the licence service, which holds the licences, over
   /v1/account (src/sun_study/licence_service/account.py). The service sets
   its own session cookie, HttpOnly, so this script never sees it: it only
   asks, and shows what comes back. Everything shown is put in as text,
   never as HTML, and a key is fetched only when it is shown or copied. */

(function () {
  "use strict";

  var SERVICE = "https://licence.loriini.app/v1/account";
  var $ = function (id) { return document.getElementById(id); };
  var sections = ["signed-out", "signing-in", "signed-in", "trouble"];
  var STATES = {
    active: "Active", trial: "Trial", ending: "Cancelled",
    payment_failed: "Payment needed", lapsed: "Lapsed", withdrawn: "Withdrawn"
  };

  function show(which) {
    sections.forEach(function (id) { $(id).hidden = id !== which; });
    $("nav-sign-out").hidden = which !== "signed-in";
    $("nav-sign-in").hidden = which === "signed-in";
    document.title = which === "signed-in" ? "Loriini — your account" : "Loriini — sign in";
  }

  function ask(method, path, body) {
    var how = { method: method, credentials: "include", headers: {} };
    if (body !== undefined) {
      how.headers["Content-Type"] = "application/json";
      how.body = JSON.stringify(body);
    }
    return fetch(SERVICE + path, how).then(function (answer) {
      return answer.json().catch(function () { return {}; }).then(function (said) {
        return { status: answer.status, said: said };
      });
    });
  }

  function trouble(sentence) {
    $("trouble-said").textContent = sentence;
    show("trouble");
  }

  function offline() {
    trouble("We could not reach your account just now. Please try again in a minute.");
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function day(iso) {
    if (!iso) return "";
    var d = new Date(iso + "T00:00:00");
    return d.toLocaleDateString("en-AU", { day: "numeric", month: "long", year: "numeric" });
  }

  function button(text) {
    var b = el("button", "button ghost", text);
    b.type = "button";
    return b;
  }

  function fact(label, value, note) {
    var cell = el("div", "fact");
    cell.appendChild(el("div", "tag", label));
    cell.appendChild(el("strong", "", value));
    if (note) cell.appendChild(el("p", "fine", note));
    return cell;
  }

  function computers(licence) {
    var wrap = el("div", "part");
    wrap.appendChild(el("h3", "", "Computers"));
    if (!licence.computers.length) {
      wrap.appendChild(el("p", "fine", "No computer is using this licence yet. Paste the key into Loriini on each computer and it appears here."));
      return wrap;
    }
    var table = el("table", "computers");
    var head = el("tr");
    ["Computer", "Version", "Last used", ""].forEach(function (h) { head.appendChild(el("th", "", h)); });
    table.appendChild(head);
    licence.computers.forEach(function (c) {
      var row = el("tr");
      row.appendChild(el("td", "", c.name));
      row.appendChild(el("td", "", c.build));
      row.appendChild(el("td", "", day(c.last_seen)));
      var cell = el("td", "do");
      var free = button("Free seat");
      free.addEventListener("click", function () {
        if (!window.confirm("Free the seat used by " + c.name + "?\n\nThe computer takes a seat again the next time Loriini runs on it.")) return;
        free.disabled = true;
        ask("POST", "/free", { number: licence.number, machine: c.machine }).then(function () { load(); }, offline);
      });
      cell.appendChild(free);
      row.appendChild(cell);
      table.appendChild(row);
    });
    wrap.appendChild(table);
    wrap.appendChild(el("p", "fine", "A seat frees itself a fortnight after its computer last used Loriini."));
    return wrap;
  }

  function keyPart(licence) {
    var wrap = el("div", "part");
    wrap.appendChild(el("h3", "", "Licence key"));
    var hidden = "•••••-•••••-•••••-•••••-•••••";
    var text = el("pre", "key", hidden);
    var actions = el("div", "actions");
    var reveal = button("Show");
    var copy = button("Copy");
    var send = button("Email it to me");
    var key = null;

    function fetchKey() {
      if (key) return Promise.resolve(key);
      return ask("POST", "/key", { number: licence.number }).then(function (a) {
        if (a.status !== 200) throw new Error(a.said.error || "");
        key = a.said.key;
        return key;
      });
    }
    reveal.addEventListener("click", function () {
      if (reveal.textContent === "Hide") {
        text.textContent = hidden;
        reveal.textContent = "Show";
        return;
      }
      fetchKey().then(function (k) { text.textContent = k; reveal.textContent = "Hide"; }, start);
    });
    copy.addEventListener("click", function () {
      fetchKey().then(function (k) { return navigator.clipboard.writeText(k); }).then(function () {
        copy.textContent = "Copied";
        setTimeout(function () { copy.textContent = "Copy"; }, 2000);
      }, function () { copy.textContent = "Show it and copy by hand"; });
    });
    send.addEventListener("click", function () {
      send.disabled = true;
      ask("POST", "/send", { number: licence.number }).then(function (a) {
        send.textContent = a.said.sent ? "Sent" : "Not sent";
        if (!a.said.sent) note.textContent = a.said.error || "We could not send it. Write to hi@loriini.app and we will.";
      }, offline);
    });
    [reveal, copy, send].forEach(function (b) { actions.appendChild(b); });
    var note = el("p", "fine", "Paste it once into Loriini on each computer. Keep it within the practice.");
    wrap.appendChild(text);
    wrap.appendChild(actions);
    wrap.appendChild(note);
    return wrap;
  }

  function licenceBlock(licence) {
    var box = el("article", "licence " + licence.state);
    var head = el("header");
    head.appendChild(el("h2", "", "Licence " + licence.number));
    if (licence.holder) head.appendChild(el("span", "tag", licence.holder));
    box.appendChild(head);

    var facts = el("div", "grid facts");
    facts.appendChild(fact("Status", STATES[licence.state] || licence.state, licence.said));
    var seats = fact("Seats", licence.online ? licence.in_use + " of " + licence.seats + " in use" : String(licence.seats),
      licence.online ? "" : "An offline key. Seats are not counted.");
    if (licence.online) {
      var meter = el("div", "meter");
      var fill = el("span");
      fill.style.width = Math.min(100, Math.round(100 * licence.in_use / Math.max(1, licence.seats))) + "%";
      meter.appendChild(fill);
      seats.appendChild(meter);
    }
    facts.appendChild(seats);
    var plan = licence.trial ? "Trial" : licence.subscription ? "Subscription" : "Paid by invoice";
    facts.appendChild(fact("Plan", plan, licence.issued ? "Since " + day(licence.issued) + "." : ""));
    box.appendChild(facts);

    if (licence.online) box.appendChild(computers(licence));
    box.appendChild(keyPart(licence));
    return box;
  }

  function render(account) {
    $("who").textContent = account.email;
    $("profile-email").textContent = account.email;
    var holders = [];
    account.licences.forEach(function (l) { if (l.holder && holders.indexOf(l.holder) < 0) holders.push(l.holder); });
    $("profile-holder").textContent = holders.join(", ") || "Not given";

    var list = $("licences");
    list.textContent = "";
    if (!account.licences.length) {
      list.appendChild(el("p", "", "There is no licence on this address any more."));
    }
    account.licences.forEach(function (l) { list.appendChild(licenceBlock(l)); });

    var go = $("billing-go");
    if (account.portal) {
      $("billing-said").textContent = "Change your card or the number of seats, download invoices, or cancel. Billing is handled by Stripe: sign in there with the same email address.";
      go.textContent = "Open billing";
      go.href = account.portal;
    } else {
      $("billing-said").textContent = "This licence is not billed by card. For an invoice or a change of seats, write to us.";
      go.textContent = "Email hi@loriini.app";
      go.href = "mailto:hi@loriini.app?subject=Loriini%20billing";
    }
    show("signed-in");
  }

  function load() {
    return ask("GET", "").then(function (a) {
      if (a.status === 200) return render(a.said);
      if (a.status === 401) return show("signed-out");
      trouble(a.said.error || "Something went wrong. Please try again in a minute.");
    }, offline);
  }

  function start() {
    var match = /signin=([A-Za-z0-9_-]+)/.exec(window.location.hash);
    if (!match) return load();
    // The token leaves the address bar at once, so it is in no history or bookmark.
    window.history.replaceState(null, "", window.location.pathname);
    show("signing-in");
    ask("POST", "/session", { token: match[1] }).then(function (a) {
      if (a.status === 200) return load();
      show("signed-out");
      $("ask-said").textContent = a.said.error || "That link did not work. Ask for another.";
    }, offline);
  }

  $("ask").addEventListener("submit", function (event) {
    event.preventDefault();
    var submit = event.target.querySelector("button");
    var email = $("email").value.trim();
    submit.disabled = true;
    $("ask-said").textContent = "";
    ask("POST", "/link", { email: email }).then(function (a) {
      submit.disabled = false;
      if (a.status !== 200) {
        $("ask-said").textContent = a.said.error || "Something went wrong. Please try again.";
        return;
      }
      $("sent-to").textContent = email;
      $("ask").hidden = true;
      $("sent").hidden = false;
    }, function () { submit.disabled = false; offline(); });
  });

  $("again").addEventListener("click", function (event) {
    event.preventDefault();
    $("sent").hidden = true;
    $("ask").hidden = false;
    $("email").focus();
  });

  function signOut(everywhere) {
    return function (event) {
      event.preventDefault();
      ask("POST", "/signout", { everywhere: everywhere }).then(function () {
        $("sent").hidden = true;
        $("ask").hidden = false;
        show("signed-out");
      }, offline);
    };
  }
  $("nav-sign-out").addEventListener("click", signOut(false));
  $("sign-out-everywhere").addEventListener("click", signOut(true));

  // A second link opened in the same tab changes only the address's fragment.
  window.addEventListener("hashchange", start);
  start();
})();
