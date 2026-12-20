/* The account page (account.html, D249).

   It talks to the licence service, which holds the licences, over
   /v1/account (src/sun_study/licence_service/account.py). The service sets
   its own session cookie, HttpOnly, so this script never sees it: it only
   asks, and shows what comes back. Everything shown is put in as text,
   never as HTML. */

(function () {
  "use strict";

  var SERVICE = "https://licence.loriini.app/v1/account";
  var $ = function (id) { return document.getElementById(id); };
  var sections = ["signed-out", "signing-in", "signed-in", "trouble"];

  function show(which) {
    sections.forEach(function (id) { $(id).hidden = id !== which; });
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
    trouble("The licence service did not answer just now. Try again in a minute.");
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

  function button(text, ghost) {
    var b = el("button", "button" + (ghost ? " ghost" : ""), text);
    b.type = "button";
    return b;
  }

  function licenceBlock(licence) {
    var box = el("article", "licence " + licence.state);
    var title = "Licence " + licence.number + (licence.holder ? " · " + licence.holder : "");
    box.appendChild(el("h2", "", title));
    box.appendChild(el("p", "state", licence.said));

    var seats = licence.in_use + " of " + licence.seats + (licence.seats === 1 ? " seat" : " seats") + " in use";
    box.appendChild(el("p", "seats", seats + (licence.online ? "" : " (an offline key: seats are not counted)")));

    if (licence.computers.length) {
      var table = el("table", "computers");
      var head = el("tr");
      ["Computer", "Version", "Last checked in", ""].forEach(function (h) { head.appendChild(el("th", "", h)); });
      table.appendChild(head);
      licence.computers.forEach(function (c) {
        var row = el("tr");
        row.appendChild(el("td", "", c.name));
        row.appendChild(el("td", "", c.build));
        row.appendChild(el("td", "", day(c.last_seen)));
        var cell = el("td");
        var free = button("Free this seat", true);
        free.addEventListener("click", function () {
          if (!window.confirm("Free the seat of " + c.name + "? It takes a seat again the next time Loriini runs there.")) return;
          free.disabled = true;
          ask("POST", "/free", { number: licence.number, machine: c.machine }).then(function (a) {
            if (a.status === 401) return start();
            load();
          }, offline);
        });
        cell.appendChild(free);
        row.appendChild(cell);
        table.appendChild(row);
      });
      box.appendChild(table);
      box.appendChild(el("p", "fine", "A computer frees its seat by itself a fortnight after it stops using Loriini."));
    }

    var keyRow = el("div", "actions");
    var showKey = button("Show the key", true);
    var copy = button("Copy the key", true);
    var send = button("Email it to me again", true);
    var keyText = el("pre", "key", licence.key);
    keyText.hidden = true;
    showKey.addEventListener("click", function () {
      keyText.hidden = !keyText.hidden;
      showKey.textContent = keyText.hidden ? "Show the key" : "Hide the key";
    });
    copy.addEventListener("click", function () {
      navigator.clipboard.writeText(licence.key).then(function () {
        copy.textContent = "Copied";
        setTimeout(function () { copy.textContent = "Copy the key"; }, 2000);
      });
    });
    send.addEventListener("click", function () {
      send.disabled = true;
      ask("POST", "/send", { number: licence.number }).then(function (a) {
        send.textContent = a.said.sent ? "Sent" : "Could not send it: write to hi@loriini.app";
      }, offline);
    });
    [showKey, copy, send].forEach(function (b) { keyRow.appendChild(b); });
    box.appendChild(keyRow);
    box.appendChild(keyText);
    return box;
  }

  function render(account) {
    $("who").textContent = account.email;
    $("profile-email").textContent = account.email;
    var holders = [];
    account.licences.forEach(function (l) { if (l.holder && holders.indexOf(l.holder) < 0) holders.push(l.holder); });
    $("profile-holder").textContent = holders.join(", ") || "—";

    var list = $("licences");
    list.textContent = "";
    if (!account.licences.length) {
      list.appendChild(el("p", "", "There is no licence on this address any more."));
    }
    account.licences.forEach(function (l) { list.appendChild(licenceBlock(l)); });

    var billing = $("billing");
    billing.textContent = "";
    if (account.portal) {
      billing.appendChild(document.createTextNode("Change the card or the number of seats, download invoices and receipts, or cancel, in Stripe's customer portal. Sign in there with this same email address. "));
      var go = el("a", "button", "Open the customer portal");
      go.href = account.portal;
      billing.appendChild(el("br"));
      billing.appendChild(go);
    } else {
      billing.appendChild(document.createTextNode("This licence is not billed through Stripe. For an invoice, a change of seats or anything else, write to "));
      var mail = el("a", "", "hi@loriini.app");
      mail.href = "mailto:hi@loriini.app?subject=Loriini%20invoice";
      billing.appendChild(mail);
      billing.appendChild(document.createTextNode("."));
    }
    show("signed-in");
  }

  function load() {
    return ask("GET", "").then(function (a) {
      if (a.status === 200) return render(a.said);
      if (a.status === 401) return show("signed-out");
      trouble(a.said.error || "Something went wrong. Try again in a minute.");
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
    submit.disabled = true;
    ask("POST", "/link", { email: $("email").value }).then(function (a) {
      submit.disabled = false;
      $("ask-said").textContent = a.said.said || a.said.error || "";
    }, function () { submit.disabled = false; offline(); });
  });

  function signOut(everywhere) {
    return function (event) {
      event.preventDefault();
      ask("POST", "/signout", { everywhere: everywhere }).then(function () { show("signed-out"); }, offline);
    };
  }
  $("sign-out").addEventListener("click", signOut(false));
  $("sign-out-everywhere").addEventListener("click", signOut(true));

  // A second link opened in the same tab changes only the address's fragment.
  window.addEventListener("hashchange", start);
  start();
})();
