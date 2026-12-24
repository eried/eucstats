/* Notifications and "Install as app": the dialog, the subscription, and where a tap goes.

   One dialog, opened from the gear menu's Notifications row and from any section's bell
   (My Crew's first). It works out the real state every time it opens -- the browser's
   permission, whether this device is subscribed, whether the reader is signed in with the
   crew pass -- so nothing outside it ever has to show "on" or "off". The switches come from
   the server's topic list, so a new kind of alert needs no change here.

   Exposes window.EUCNotify = { open(section), install(), canInstall(), routeTap(url) }. */
(function () {
  "use strict";

  var API = "/api/v1/push";
  var deferred = null;            // the browser's install prompt, kept for the button

  // A Clarity event, by name only. A no-op where Clarity is not loaded (local, dev, tests).
  function tag(n) { try { if (typeof window.clarity === "function") window.clarity("event", n); } catch (e) {} }
  function T(k, v) { return typeof window.t === "function" ? window.t(k, v) : k; }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  var ua = navigator.userAgent || "";
  var isIOS = /iP(hone|ad|od)/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  function standalone() {
    try {
      return window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
    } catch (e) { return false; }
  }
  function pushable() {
    return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  }

  // --- install -------------------------------------------------------------------------

  window.addEventListener("beforeinstallprompt", function (e) { e.preventDefault(); deferred = e; });
  window.addEventListener("appinstalled", function () { deferred = null; });

  function canInstall() { return !standalone() && (!!deferred || isIOS); }

  var ICON_PHONE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18h2"/></svg>';
  var ICON_SHARE = '<svg class="ntfshare" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12M8 7l4-4 4 4"/><path d="M5 11v9h14v-9"/></svg>';
  var ICON_LOCK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>';
  var ICON_BELL = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>';

  function iosSteps(withSignin) {
    return '<div class="ntfstep">' + ICON_PHONE + "<div><b>" + esc(T("push.ios.h")) + "</b><ol>"
      + "<li>" + T("push.ios.1", { share: ICON_SHARE }) + "</li>"
      + "<li>" + esc(T("push.ios.2")) + "</li>"
      + "<li>" + esc(T("push.ios.3")) + "</li>"
      + (withSignin ? "<li>" + esc(T("push.ios.signin")) + "</li>" : "")
      + "</ol></div></div>";
  }

  function install() {
    if (deferred) {
      var d = deferred;
      deferred = null;
      tag("install_prompt");
      try { d.prompt(); } catch (e) {}
      return;
    }
    tag(isIOS ? "install_steps_ios" : "install_steps");
    window.openModal(T("push.install.h"),
      '<div class="ntf">' + (isIOS ? iosSteps(false)
        : '<div class="ntfstep">' + ICON_PHONE + "<div>" + esc(T("push.install.android")) + "</div></div>")
      + "</div>");
  }

  // --- the server --------------------------------------------------------------------------

  function post(path, body) {
    return fetch(API + path, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {})
    }).then(function (r) {
      if (!r.ok) throw new Error("push " + path + " " + r.status);
      return r.json();
    });
  }

  function registration() {
    if (!("serviceWorker" in navigator)) return Promise.resolve(null);
    return navigator.serviceWorker.register("/sw.js").then(function () {
      return navigator.serviceWorker.ready;
    }).catch(function () { return null; });
  }

  function currentSub() {
    if (!pushable()) return Promise.resolve(null);
    return registration().then(function (reg) {
      return reg ? reg.pushManager.getSubscription() : null;
    }).catch(function () { return null; });
  }

  function keyBytes(b64) {
    var s = (b64 + "===".slice((b64.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/");
    var raw = atob(s), out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  function sameKey(sub, key) {
    var k = sub && sub.options && sub.options.applicationServerKey;
    if (!k) return true;                        // the browser does not say: trust it
    var a = new Uint8Array(k);
    if (a.length !== key.length) return false;
    for (var i = 0; i < a.length; i++) if (a[i] !== key[i]) return false;
    return true;
  }

  function lang() {
    try { return document.documentElement.lang || "en"; } catch (e) { return "en"; }
  }

  // --- the dialog --------------------------------------------------------------------------

  var view = { section: null, state: null, sub: null };

  function body() { return document.getElementById("sheetbody"); }

  function switchRow(t, on, disabled) {
    var sub = t.id === "crew:lost" ? T("push.lost.sub") : t.id === "crew:request" ? T("push.request.sub") : "";
    return '<label class="ntfop' + (disabled ? " dis" : "") + '"><span>' + esc(T(t.label_key))
      + (sub ? "<small>" + esc(sub) + "</small>" : "") + "</span>"
      + '<input type="checkbox" data-topic="' + esc(t.id) + '"' + (on ? " checked" : "")
      + (disabled ? " disabled" : "") + '><i class="ntfsw"></i></label>';
  }

  function topicsInOrder(st) {
    var sec = view.section;
    return st.topics.slice().sort(function (a, b) {
      return (a.section === sec ? 0 : 1) - (b.section === sec ? 0 : 1);
    });
  }

  function html() {
    var st = view.state, sub = view.sub;
    // The error line is here too: a /push/state that fails while this shows had nowhere to
    // say so, and the dialog read "Checking this device..." for ever.
    if (!st) return '<div class="ntf"><p class="ntfnote ntfload">' + esc(T("push.loading")) + "</p>"
      + '<p class="ntferr" role="alert" hidden></p></div>';
    var following = st.known ? st.following : [];
    var on = !!(sub && st.known && following.length);
    var h = '<div class="ntf">';

    if (!pushable() && isIOS && !standalone()) {
      return h + iosSteps(true) + "</div>";
    }
    if (!pushable()) {
      return h + '<div class="ntfstep">' + ICON_BELL + "<div>" + esc(T("push.unsupported")) + "</div></div></div>";
    }
    var shown = topicsInOrder(st);
    if (!st.signed_in && !shown.length) {
      h += '<div class="ntfstep">' + ICON_LOCK + "<div><b>" + esc(T("push.signin.h")) + "</b><br>"
        + esc(T("push.signin.p")) + "</div></div>"
        + '<div class="crewacts ntfacts">'
        + (on ? '<button class="crewbtn ghost" data-act="off">' + esc(T("push.off")) + "</button>" : "")
        + '<button class="crewbtn" data-act="signin">' + esc(T("push.signin.btn")) + "</button></div>";
      return h + "</div>";
    }
    var blocked = window.Notification && Notification.permission === "denied";
    if (blocked) {
      h += '<div class="ntfstep">' + ICON_BELL + "<div><b>" + esc(T("push.blocked.h")) + "</b><br>"
        + esc(T("push.blocked.p")) + "</div></div>";
    }
    h += '<div class="ntfops">' + shown.map(function (t) {
      var ticked = on ? following.indexOf(t.id) >= 0 : true;
      return switchRow(t, ticked, blocked);
    }).join("") + "</div>";
    if (!blocked) {
      h += on
        ? '<p class="ntfnote">' + esc(T("push.note.device")) + '</p><div class="crewacts ntfacts">'
          + '<button class="crewbtn ghost" data-act="off">' + esc(T("push.off")) + "</button></div>"
        : '<p class="ntfnote">' + esc(T("push.note.ask")) + '</p><div class="crewacts ntfacts">'
          + '<button class="crewbtn" data-act="on">' + esc(T("push.on")) + "</button></div>";
    }
    return h + '<p class="ntferr" role="alert" hidden></p></div>';
  }

  function ticked() {
    var out = [];
    body().querySelectorAll("input[data-topic]").forEach(function (c) { if (c.checked) out.push(c.dataset.topic); });
    return out;
  }

  function fail() {
    var e = body() && body().querySelector(".ntferr");
    if (e) { e.textContent = T("push.error"); e.hidden = false; }
    var l = body() && body().querySelector(".ntfload");
    if (l) l.remove();                          // it is not checking any more
    busy(false);
  }

  // While Turn on / Turn off is working, its buttons ignore further taps: a double tap
  // would otherwise send two subscribes at once. A redraw brings fresh buttons back.
  function busy(on) {
    var b = body();
    if (b) b.querySelectorAll('[data-act="on"],[data-act="off"]').forEach(function (x) { x.disabled = on; });
  }

  function subscribeWith(sub, topics) {
    return post("/subscribe", { subscription: sub.toJSON(), lang: lang(), topics: topics || ticked() })
      .then(function (st) { view.state = st; view.sub = sub; draw(); return st; });
  }

  // Alerts are written on the server in the language the device last told it. Told again
  // whenever it may have changed: the language picker, opening the dialog, and each load.
  function syncLang() {
    if (!pushable() || Notification.permission !== "granted") return Promise.resolve();
    return currentSub().then(function (sub) {
      if (!sub) return null;
      return post("/state", { endpoint: sub.endpoint }).then(function (st) {
        if (st.known && st.following.length && st.lang !== lang()) {
          return post("/subscribe", { subscription: sub.toJSON(), lang: lang(), topics: st.following });
        }
        return null;
      });
    }).catch(function () {});
  }

  function turnOn() {
    Notification.requestPermission().then(function (perm) {
      if (perm !== "granted") { tag("push_denied"); return refresh(); }
      return Promise.all([registration(), fetch(API + "/key").then(function (r) { return r.json(); })])
        .then(function (rk) {
          var reg = rk[0];
          if (!reg) throw new Error("no service worker");
          var key = keyBytes(rk[1].key);
          var fresh = function () {
            return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
          };
          // A subscription made against another key (the server's key was replaced, say by a
          // restore without data/vapid.json) can never receive anything: swap it, don't reuse it.
          return reg.pushManager.getSubscription().then(function (s) {
            if (!s) return fresh();
            if (sameKey(s, key)) return s;
            return s.unsubscribe().catch(function () {}).then(fresh);
          });
        })
        .then(subscribeWith)
        .then(function () { tag("push_on"); });
    }).catch(fail);
  }

  function turnOff() {
    var sub = view.sub;
    var ep = sub ? sub.endpoint : null;
    (sub ? sub.unsubscribe().catch(function () {}) : Promise.resolve())
      .then(function () { return ep ? post("/unsubscribe", { endpoint: ep }) : null; })
      .then(function () { tag("push_off"); return refresh(); }).catch(fail);
  }

  function bind() {
    var b = body();
    if (!b) return;
    b.querySelectorAll("[data-act]").forEach(function (btn) {
      btn.onclick = function () {
        var a = btn.dataset.act;
        if ((a === "on" || a === "off") && btn.disabled) return;
        if (a === "on") { busy(true); turnOn(); }
        else if (a === "off") { busy(true); turnOff(); }
        else if (a === "signin") {
          var c = document.getElementById("sheetclose");
          if (c) c.click();
          var d = document.querySelector('.dock button[data-p="crews"]');
          if (d) d.click();
        }
      };
    });
    // A switch changed while already on: tell the server straight away.
    b.querySelectorAll("input[data-topic]").forEach(function (c) {
      c.onchange = function () {
        if (view.sub && view.state && view.state.known) subscribeWith(view.sub).catch(fail);
      };
    });
  }

  function draw() {
    var b = body();
    if (!b || !b.querySelector(".ntf")) return;      // the dialog was closed or replaced
    b.innerHTML = html();
    bind();
  }

  function refresh() {
    return currentSub().then(function (sub) {
      view.sub = sub;
      return post("/state", { endpoint: sub ? sub.endpoint : null });
    }).then(function (st) {
      view.state = st;
      draw();
      if (st.known && st.following.length && st.lang !== lang()) syncLang();
    }).catch(function () { view.state = null; fail(); });
  }

  function open(section) {
    view = { section: section || null, state: null, sub: null };
    window.openModal(T("push.title"), html());
    refresh();
  }

  // --- where a tap goes --------------------------------------------------------------------

  function waitFor(sel, ms) {
    return new Promise(function (resolve) {
      var t0 = Date.now();
      (function look() {
        var el = document.querySelector(sel);
        if (el) return resolve(el);
        if (Date.now() - t0 > ms) return resolve(null);
        setTimeout(look, 120);
      })();
    });
  }

  function openCrews() {
    var b = document.querySelector('.dock button[data-p="crews"]');
    var panel = document.getElementById("panel");
    var already = panel && panel.classList.contains("open") && panel.dataset.sec === "crews";
    if (b && !already) b.click();
    // Already open means drawn before whatever the alert is about arrived (a new request, a
    // new rider): redraw it, the way its own refresh button does, or there is nothing to find.
    if (already) { var r = document.getElementById("prefresh"); if (r) r.click(); }
    return waitFor("details.crewmine-wrap", 8000).then(function (w) {
      if (w && !w.open) w.open = true;
      return w;
    });
  }

  function flash(el) {
    if (!el) return;
    // Past the roster's fold too: it shows six rows and hides the rest, newest last, so the
    // rider a join alert is about is usually a hidden row. Its own "Show all" first, so the
    // button and its count agree with what is shown.
    if (el.closest("[hidden]")) {
      var more = document.getElementById("cr-more");
      if (more && !more.hidden) more.click();
      for (var hd = el.closest("[hidden]"); hd; hd = el.closest("[hidden]")) hd.hidden = false;
    }
    // Unfold whatever holds it (the roster lives in the folded "Manage crew" section): a lit
    // row inside a closed <details> is a tap that shows nothing.
    for (var d = el.parentElement; d; d = d.parentElement) {
      if (d.tagName === "DETAILS" && !d.open) d.open = true;
    }
    el.classList.add("ntfhi");
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    setTimeout(function () { el.classList.remove("ntfhi"); }, 4000);
  }

  function tileBox(tile) {
    var p = tile.split("/"), z = +p[0], x = +p[1], y = +p[2], n = Math.pow(2, z);
    function lon(xx) { return xx / n * 360 - 180; }
    function lat(yy) { var r = Math.PI - 2 * Math.PI * yy / n; return 180 / Math.PI * Math.atan(0.5 * (Math.exp(r) - Math.exp(-r))); }
    return [lon(x), lat(y + 1), lon(x + 1), lat(y)];
  }

  var lostTimer = null;
  function clearLost() {
    var m = window.EUCMap;
    if (lostTimer) { clearTimeout(lostTimer); lostTimer = null; }
    document.querySelectorAll(".ntflost").forEach(function (c) { c.remove(); });
    try {
      if (m.getLayer("ntf-lost")) m.removeLayer("ntf-lost");
      if (m.getSource("ntf-lost")) m.removeSource("ntf-lost");
    } catch (e) {}
  }

  function showLost(id) {
    return fetch(API + "/alert/" + encodeURIComponent(id)).then(function (r) {
      return r.ok ? r.json() : null;
    }).then(function (a) {
      var m = window.EUCMap;
      if (!a || !m || !a.tiles || !a.tiles.length) return;
      clearLost();
      var w = 180, s = 90, e = -180, nn = -90;
      var feats = a.tiles.map(function (t) {
        var b = tileBox(t);
        w = Math.min(w, b[0]); s = Math.min(s, b[1]); e = Math.max(e, b[2]); nn = Math.max(nn, b[3]);
        return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[
          [b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]] } };
      });
      var sec = getComputedStyle(document.documentElement).getPropertyValue("--sec").trim() || "#ff8ad8";
      m.addSource("ntf-lost", { type: "geojson", data: { type: "FeatureCollection", features: feats } });
      m.addLayer({ id: "ntf-lost", type: "line", source: "ntf-lost", paint: { "line-color": sec, "line-width": 2 } });
      // Framed clear of what sits over the map: the dock below and the chip (top: 76px in
      // notify.css, about 36px tall) above. A flat 60px put the bottom row under the dock.
      var dock = document.querySelector(".dock");
      var below = dock ? Math.max(60, window.innerHeight - dock.getBoundingClientRect().top + 24) : 60;
      m.fitBounds([[w, s], [e, nn]], { padding: { top: 136, bottom: below, left: 60, right: 60 },
                                       maxZoom: 15, duration: 900 });
      // Who took them, on the map, for as long as the outline shows.
      var chip = document.createElement("div");
      chip.className = "ntflost";
      chip.setAttribute("role", "status");
      chip.textContent = T("push.crew.lost.body", { crew: a.crew, n: feats.length });
      document.body.appendChild(chip);
      m.once("click", clearLost);
      lostTimer = setTimeout(clearLost, 20000);
      window.__ntfLost = { crew: a.crew, n: feats.length };
    }).catch(function () {});
  }

  // A tap that opened a fresh window lands before the map has loaded and before the intro
  // has run: routing then would click nothing and draw on no map, or frame the squares and
  // have the intro's fly-to carry the camera off them. It used to wait for `.intro` to lose
  // `inert`, which nothing sets; the page marks the intro done once its fly-to has started.
  function pageReady(ms) {
    return new Promise(function (resolve) {
      var t0 = Date.now();
      (function look() {
        var ok = window.EUCMap && document.documentElement.dataset.intro === "done";
        if (ok || Date.now() - t0 > ms) return resolve(!!ok);
        setTimeout(look, 150);
      })();
    });
  }

  function routeTap(url) {
    return pageReady(30000).then(function () { return route(url); });
  }

  function route(url) {
    var h = "";
    try { h = new URL(url, location.href).hash; } catch (e) { h = url || ""; }
    var m;
    if ((m = /^#crews\/lost\/([A-Za-z0-9_-]{1,40})$/.exec(h))) return showLost(m[1]);
    if (h === "#crews/mine/requests") {
      return openCrews().then(function () { return waitFor(".crewpend.crewknock", 4000); }).then(flash);
    }
    if ((m = /^#crews\/mine\/rider\/([A-Za-z0-9_-]{1,40})$/.exec(h))) {
      var handle = m[1];
      return openCrews().then(function () {
        return waitFor('[data-handle="' + handle + '"]', 4000);
      }).then(flash);
    }
    return Promise.resolve();
  }

  // A tap while a window is open arrives as a message from the service worker; a tap that
  // opened a new window arrives as the hash it loaded with.
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", function (e) {
      if (e.data && e.data.type === "open") {
        try { history.replaceState(null, "", e.data.url); } catch (err) {}
        routeTap(e.data.url);
      }
    });
    window.addEventListener("load", function () { registration().then(syncLang); });
  }
  function routeOnLoad() {
    if (/^#crews\//.test(location.hash)) routeTap(location.href);
  }
  if (document.readyState === "complete") routeOnLoad(); else window.addEventListener("load", routeOnLoad);
  // And a hash changed in place (a link, or the service worker's navigate fallback), which
  // reloads nothing and so never reaches the load handler.
  window.addEventListener("hashchange", routeOnLoad);

  // A section's bell, wherever it is rendered. Captured on the document so a bell inside a
  // <summary> opens the dialog without folding the card under it, and so a re-render of the
  // card never leaves an unbound bell behind.
  document.addEventListener("click", function (e) {
    var b = e.target && e.target.closest && e.target.closest(".ntfbell");
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    open(b.dataset.section || "crew");
  }, true);

  window.EUCNotify = { syncLang: syncLang, open: open, install: install, canInstall: canInstall, routeTap: routeTap, bell: ICON_BELL };
})();
