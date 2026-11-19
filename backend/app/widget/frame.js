(function () {
  "use strict";
  var token = new URLSearchParams(location.search).get("token") || "";
  var api = "/api/public/widget/" + encodeURIComponent(token);
  var storeKey = "astradesk_session_" + token;
  var $ = function (id) { return document.getElementById(id); };
  var log = $("log"), input = $("input"), send = $("send"), statusEl = $("status");
  var seen = {}, lastAt = null, pollTimer = null, busy = false;

  function getSession() { try { return localStorage.getItem(storeKey); } catch (e) { return null; } }
  function setSession(v) { try { v ? localStorage.setItem(storeKey, v) : localStorage.removeItem(storeKey); } catch (e) {} }
  var session = getSession();

  function setStatus(t) { statusEl.textContent = t || ""; statusEl.style.padding = t ? "6px 12px" : "0 12px"; }

  function addBubble(role, text, who) {
    if (who) {
      var w = document.createElement("div");
      w.className = "who" + (role === "customer" ? " right" : "");
      w.textContent = who;
      log.appendChild(w);
    }
    var b = document.createElement("div");
    b.className = "msg " + role;
    b.textContent = text; // never innerHTML
    log.appendChild(b);
    log.scrollTop = log.scrollHeight;
  }

  function render(messages) {
    messages.forEach(function (m) {
      if (seen[m.id]) return;
      seen[m.id] = true;
      if (!lastAt || m.created_at > lastAt) lastAt = m.created_at;
      addBubble(m.role, m.content, m.role === "agent" ? "Team" : null);
    });
  }

  function request(method, path, body) {
    var headers = { "Content-Type": "application/json" };
    if (session) headers["X-Widget-Session"] = session;
    return fetch(api + path, { method: method, headers: headers, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (data) {
          if (!r.ok) { var e = new Error(data.detail || "Something went wrong"); e.status = r.status; throw e; }
          return data;
        });
      });
  }

  function startSession() {
    var name = $("nameInput").value.trim();
    return request("POST", "/sessions", name ? { name: name } : {}).then(function (d) {
      session = d.session_token; setSession(session);
      $("nameRow").style.display = "none";
      startPolling();
    });
  }

  function poll() {
    if (!session) return;
    var q = lastAt ? "?after=" + encodeURIComponent(lastAt) : "";
    request("GET", "/messages" + q).then(function (d) { render(d.messages); }).catch(function (e) {
      if (e.status === 401) { session = null; setSession(null); stopPolling(); }
    });
  }
  // Live updates: a fetch-streamed SSE connection signals new messages; a slow poll is the fallback.
  var streamAbort = null, streamAttempt = 0, streamTimer = null;

  function openStream() {
    if (!session || streamAbort || !window.ReadableStream || !window.TextDecoder) return;
    streamAbort = new AbortController();
    var mine = streamAbort;
    fetch(api + "/events", { headers: { "X-Widget-Session": session, "Accept": "text/event-stream" }, signal: mine.signal })
      .then(function (r) {
        if (r.status === 401) { session = null; setSession(null); stopPolling(); throw new Error("expired"); }
        if (!r.ok || !r.body) throw new Error("stream " + r.status);
        var reader = r.body.getReader(), decoder = new TextDecoder(), buffer = "";
        function pump() {
          return reader.read().then(function (res) {
            if (res.done) return;
            buffer += decoder.decode(res.value, { stream: true });
            var idx;
            while ((idx = buffer.indexOf("\n\n")) >= 0) {
              var block = buffer.slice(0, idx); buffer = buffer.slice(idx + 2);
              if (block.indexOf("event: ready") === 0) { streamAttempt = 0; poll(); }
              else if (block.indexOf("event: message") === 0) { poll(); }
            }
            return pump();
          });
        }
        return pump();
      })
      .catch(function () {})
      .then(function () {
        if (streamAbort === mine) streamAbort = null;
        if (!session) return;
        streamAttempt += 1;
        var delay = Math.min(30000, 1000 * Math.pow(2, Math.min(streamAttempt - 1, 5)));
        streamTimer = setTimeout(openStream, streamAttempt === 1 ? 500 : delay);
      });
  }

  function startPolling() {
    stopPolling();
    pollTimer = setInterval(poll, 30000);
    openStream();
  }
  function stopPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = null;
    if (streamTimer) clearTimeout(streamTimer);
    streamTimer = null;
    if (streamAbort) { var a = streamAbort; streamAbort = null; a.abort(); }
  }

  function submit(ev) {
    ev.preventDefault();
    var text = input.value.trim();
    if (!text || busy) return;
    busy = true; send.disabled = true; setStatus("");
    var ensure = session ? Promise.resolve() : startSession();
    ensure
      .then(function () { return request("POST", "/messages", { content: text }); })
      .catch(function (e) {
        if (e.status === 401) { // expired session: start a fresh one and retry once
          session = null; setSession(null);
          return startSession().then(function () { return request("POST", "/messages", { content: text }); });
        }
        throw e;
      })
      .then(function (d) { input.value = ""; render(d.messages); })
      .catch(function (e) { setStatus(e.message); })
      .then(function () { busy = false; send.disabled = false; input.focus(); });
  }

  $("form").addEventListener("submit", submit);
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(e); }
  });

  request("GET", "/config").then(function (c) {
    $("title").textContent = c.business_name;
    $("subtitle").textContent = c.online ? "We usually reply instantly" : "Chat is currently offline";
    addBubble("assistant", c.greeting);
    if (!c.online) { input.disabled = true; send.disabled = true; }
    if (session) { poll(); startPolling(); } else { $("nameRow").style.display = "block"; }
  }).catch(function () {
    $("title").textContent = "Chat unavailable";
    input.disabled = true; send.disabled = true;
  });
})();
