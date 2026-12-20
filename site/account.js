/* The account page (account.html, D250).

   It talks to the licence service, which holds the accounts and the
   licences, over /v1/account (src/sun_study/licence_service/account.py).
   The service sets its own cookies, HttpOnly, so this script never sees
   them: it only asks, and shows what comes back. Everything shown is put in
   as text, never as HTML, and a key is fetched only when it is shown or
   copied. A link from an email carries its token after the #, which leaves
   the address bar as soon as it is read. */

(function () {
  "use strict";

  var SERVICE = "https://licence.loriini.app/v1/account";
  var $ = function (id) { return document.getElementById(id); };
  var sections = ["signed-out", "working", "signed-in", "trouble"];
  var forms = ["signin", "signup", "forgot", "reset", "confirm", "sent"];
  var TITLES = {
    signin: "Sign in.", signup: "Create your account.", forgot: "Forgot password.",
    reset: "Set a new password.", confirm: "Confirm your email.", sent: "Sign in."
  };
  var STATES = {
    active: "Active", trial: "Trial", ending: "Cancelled",
    payment_failed: "Payment needed", lapsed: "Lapsed", withdrawn: "Withdrawn"
  };
  var token = "";      // of the emailed link being finished
  var intent = "";     // "try" or "buy": which tab brought the visitor here

  function show(which) {
    sections.forEach(function (id) { $(id).hidden = id !== which; });
    $("nav-sign-out").hidden = which !== "signed-in";
    $("nav-sign-in").hidden = which === "signed-in";
    document.title = which === "signed-in" ? "Loriini — your account" : "Loriini — sign in";
  }

  /* One of the signed-out forms, with the conditions of Try or Buy over the
     two that somebody new meets. */
  function form(which) {
    forms.forEach(function (id) { $(id).hidden = id !== which; });
    $("out-title").textContent = TITLES[which];
    var selling = which === "signin" || which === "signup";
    var landing = selling && (intent === "try" || intent === "buy");
    $("land-try").hidden = !(landing && intent === "try");
    $("land-buy").hidden = !(landing && intent === "buy");
    $("about-try").hidden = $("land-try").hidden;
    $("about-buy").hidden = $("land-buy").hidden;
    $("out-title").hidden = landing;
    $("form-title").hidden = !landing;
    $("form-title").textContent = which === "signin" ? "Sign in to carry on" : "Create your account";
    $("form-note").hidden = !landing;
    $("form-note").textContent = intent === "try"
      ? "The trial starts from your account, on the day you choose."
      : "You choose monthly or yearly, and the number of seats, once you are signed in.";
    $("portal-note").hidden = which !== "signin";
    $("up-phone").required = intent === "try";
    $("up-phone-note").textContent = intent === "try" ? "needed for the free trial" : "optional, needed for a free trial";
    show("signed-out");
    var first = $(which).querySelector("input:not([hidden])");
    if (first && !landing) first.focus();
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

  /* A form's submit: its fields sent, its button held meanwhile, and what
     went wrong said under it. `then` gets the answer when it is a 200. */
  function on(id, path, fields, then) {
    var node = $(id);
    node.addEventListener("submit", function (event) {
      event.preventDefault();
      var submit = node.querySelector("button[type=submit]");
      var said = node.querySelector(".said");
      var body = fields(node);
      submit.disabled = true;
      said.textContent = "";
      ask("POST", path, body).then(function (a) {
        submit.disabled = false;
        if (a.status === 200) return then(a.said, body, said);
        said.textContent = a.said.error || "Something went wrong. Please try again.";
      }, function () {
        submit.disabled = false;
        said.textContent = "We could not reach the service just now. Please try again in a minute.";
      });
    });
  }

  function value(node, name) { return node.elements[name].value; }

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
    $("pf-name").value = account.name;
    $("pf-company").value = account.company;
    $("pf-phone").value = account.phone;
    $("pw-email").value = account.email;

    var list = $("licences");
    list.textContent = "";
    account.licences.forEach(function (l) { list.appendChild(licenceBlock(l)); });

    // The trial while it is open to this account, and the subscriptions
    // unless one is already running.
    var paying = account.licences.some(function (l) { return !l.trial && (l.state === "active" || l.state === "payment_failed"); });
    var trying = account.trial !== "no";
    $("offer-try").hidden = !trying;
    $("offer-buy").hidden = paying;
    $("offers").hidden = !trying && paying;
    $("trial-phone-row").hidden = account.trial !== "phone";
    $("trial-phone").required = account.trial === "phone";
    $("trial-phone").value = account.phone;
    ["buy-monthly", "buy-yearly"].forEach(function (id) {
      var link = $(id);
      link.href = link.getAttribute("data-link") + "?prefilled_email=" + encodeURIComponent(account.email) + "&locked_prefilled_email=true";
    });

    var go = $("billing-go");
    if (account.portal) {
      $("billing-said").textContent = "Change your card or the number of seats, download invoices, or cancel. Billing is handled by Stripe: sign in there with the same email address.";
      go.textContent = "Open billing";
      go.href = account.portal;
      go.hidden = false;
    } else if (account.licences.some(function (l) { return !l.trial; })) {
      $("billing-said").textContent = "This licence is not billed by card. For an invoice or a change of seats, write to us.";
      go.textContent = "Email hi@loriini.app";
      go.href = "mailto:hi@loriini.app?subject=Loriini%20billing";
      go.hidden = false;
    } else {
      $("billing-said").textContent = "Nothing to pay yet. Once you subscribe, your card, seats and invoices are managed here.";
      go.hidden = true;
    }
    show("signed-in");
  }

  function load() {
    return ask("GET", "").then(function (a) {
      if (a.status === 200) return render(a.said);
      if (a.status === 401) return form(intent ? "signup" : "signin");
      trouble(a.said.error || "Something went wrong. Please try again in a minute.");
    }, offline);
  }

  /* What the address's # asks for: a link from an email (confirm, reset),
     a form (signin, signup, forgot), or the tab that led here (try, buy). */
  function start() {
    var hash = window.location.hash.replace(/^#/, "");
    var link = /^(confirm|reset)=([A-Za-z0-9_-]+)$/.exec(hash);
    if (hash) window.history.replaceState(null, "", window.location.pathname);
    if (link && link[1] === "reset") {
      token = link[2];
      return form("reset");
    }
    if (link) {
      token = link[2];
      show("working");
      return ask("POST", "/confirm", { token: token }).then(function (a) {
        if (a.status === 200 && a.said.confirmed) return load();
        if (a.status === 200 && a.said.password_needed) return form("confirm");
        form("signin");
        $("signin").querySelector(".said").textContent = a.said.error || "That link did not work.";
      }, offline);
    }
    if (hash === "try" || hash === "buy") intent = hash;
    if (hash === "signin" || hash === "signup" || hash === "forgot") return form(hash);
    return load();
  }

  on("signin", "/signin", function (f) {
    return { email: value(f, "email").trim(), password: value(f, "password") };
  }, function () { $("in-password").value = ""; load(); });

  on("signup", "/signup", function (f) {
    return {
      name: value(f, "name"), company: value(f, "company"), email: value(f, "email").trim(),
      phone: value(f, "phone"), password: value(f, "password")
    };
  }, function (said, sent) {
    $("up-password").value = "";
    $("sent-said").textContent = "We have sent a link to " + sent.email + ". Open it to confirm the address and finish creating your account. It works for an hour.";
    form("sent");
  });

  on("forgot", "/forgot", function (f) {
    return { email: value(f, "email").trim() };
  }, function (said, sent) {
    $("sent-said").textContent = "If " + sent.email + " has an account, a link to set a new password is on its way. It works for an hour.";
    form("sent");
  });

  on("reset", "/reset", function (f) {
    return { token: token, password: value(f, "password") };
  }, function () { token = ""; $("rs-password").value = ""; load(); });

  on("confirm", "/confirm", function (f) {
    return { token: token, password: value(f, "password") };
  }, function () { token = ""; $("cf-password").value = ""; load(); });

  on("profile", "/profile", function (f) {
    return { name: value(f, "name"), company: value(f, "company"), phone: value(f, "phone") };
  }, function (said, sent, note) { note.textContent = "Saved."; load(); });

  on("password", "/password", function (f) {
    return { current: value(f, "current"), password: value(f, "password") };
  }, function (said, sent, note) {
    $("pw-current").value = "";
    $("pw-new").value = "";
    note.textContent = "Password changed. Other devices have been signed out.";
  });

  /* The trial: the phone number saved first where the account has none. */
  $("trial").addEventListener("submit", function (event) {
    event.preventDefault();
    var node = event.target;
    var submit = node.querySelector("button[type=submit]");
    var said = node.querySelector(".said");
    var fail = function (a) {
      submit.disabled = false;
      said.textContent = (a && a.said && a.said.error) || "Something went wrong. Please try again.";
    };
    submit.disabled = true;
    said.textContent = "";
    var first = $("trial-phone-row").hidden ? Promise.resolve({ status: 200 }) : ask("POST", "/profile", {
      name: $("pf-name").value, company: $("pf-company").value, phone: $("trial-phone").value
    });
    first.then(function (a) {
      if (a.status !== 200) return fail(a);
      return ask("POST", "/trial", { seats: Number(value(node, "seats")) }).then(function (b) {
        if (b.status !== 200) return fail(b);
        submit.disabled = false;
        load();
      });
    }).catch(function () { fail(); });
  });

  function signOut(everywhere) {
    return function (event) {
      event.preventDefault();
      ask("POST", "/signout", { everywhere: everywhere }).then(function () {
        intent = "";
        form("signin");
      }, offline);
    };
  }
  $("nav-sign-out").addEventListener("click", signOut(false));
  $("sign-out-everywhere").addEventListener("click", signOut(true));

  // The forms' own links (#signup, #forgot) and a second emailed link opened
  // in the same tab change only the address's fragment.
  Array.prototype.forEach.call(document.querySelectorAll("[data-go]"), function (button) {
    button.addEventListener("click", function () {
      $("form-title").scrollIntoView({ behavior: "smooth", block: "start" });
      var shown = forms.filter(function (id) { return !$(id).hidden; })[0];
      var first = shown && $(shown).querySelector("input:not([hidden])");
      if (first) first.focus({ preventScroll: true });
    });
  });
  window.addEventListener("hashchange", start);
  start();
})();
