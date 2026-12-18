/* Florence phone client. No build step. Texts wait in an outbox until the server confirms them. */
(() => {
  "use strict";
  const token = document.body.dataset.token;
  const child = document.body.dataset.child || "Sam";
  const $ = (id) => document.getElementById(id);
  const K = (k) => `fl-${k}-${token}`;
  const api = (p) => `/api/f/${token}${p}`;

  function load(k, d) { try { const v = JSON.parse(localStorage.getItem(K(k))); return v ?? d; } catch (e) { return d; } }
  function save(k, v) { try { localStorage.setItem(K(k), JSON.stringify(v)); } catch (e) { /* storage full: the outbox still lives in memory */ } }
  function uuid() { return (crypto.randomUUID && crypto.randomUUID()) || (Date.now().toString(36) + Math.random().toString(36).slice(2)); }
  function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }

  let outbox = load("outbox", []);
  let cache = load("thread", []);
  let lastId = 0;
  let openQ = null;
  let busy = false;
  let synced = false;
  let offlineNoted = false;
  let lastSentAt = 0;
  const answered = new Set();
  const thread = $("thread");
  const shown = new Map();

  // ------------------------------------------------------------- thread
  const kindLabels = { seizure: "Seizure", fall: "Fall", sleep: "Sleep", food: "Eating", mood_behavior: "Mood", illness: "Illness",
    note: "Note", doctor_question: "Question", dose_event: "Dose", med: "Medicine" };

  // The label already says what it is: "Dose" over "Dose: keppra" reads as "Dose" over "keppra".
  function detail(kind, line) {
    const k = (kindLabels[kind] || "").toLowerCase();
    let l = (line || "").replace(/^question for the doctor:\s*/i, "");
    const low = l.toLowerCase();
    if (k && low === k) return "time not given";
    if (k && (low.startsWith(k + ": ") || low.startsWith(k + ", "))) l = l.slice(k.length + 2);
    return l;
  }

  function renderMessage(m) {
    const li = el("li", "msg " + (m.dir === "in" ? "me" : "fl"));
    li.dataset.id = m.id;
    const meta = m.meta || {};
    if (meta.kind === "gate") li.classList.add("alert");
    if (meta.kind === "edit") li.classList.add("edit");
    let body = m.body || "";
    if (meta.question) {
      const n = (meta.question.options || []).length;
      body = body.split("\n").slice(0, -n).join("\n") || body;
    }
    if (m.dir === "out" && meta.cards && meta.cards.length > 1) {
      // the cards carry each saved line; the bubble keeps the header and any note
      body = body.split("\n").filter((l) => !l.startsWith("- ")).join("\n");
    }
    const bubble = el("div", "bubble", body);
    li.appendChild(bubble);
    if (meta.kind === "gate" && m.dir === "out") {
      const calls = el("div", "calls");
      const link = (href, label, cls) => { const a = el("a", cls, label); a.href = href; calls.appendChild(a); };
      if (/\b911\b/.test(body)) link("tel:911", "Call 911", "call go");
      if (/\b988\b/.test(body)) { link("tel:988", "Call 988", "call"); link("sms:988", "Text 988", "call"); }
      if (calls.childElementCount) li.appendChild(calls);
    }
    if (meta.cards && meta.cards.length === 1 && m.dir === "out") {
      const c = meta.cards[0];
      li.dataset.kind = c.kind;
      if (c.status === "did_not_happen") li.classList.add("zero");
      const b = el("button", "bubble-act", "See or fix");
      b.type = "button";
      b.setAttribute("aria-label", `See or fix: ${c.line}`);
      b.addEventListener("click", () => openEntry(c.entry));
      bubble.appendChild(b);
    } else if (meta.cards && meta.cards.length && m.dir === "out") {
      li.classList.add("has-list");
      const head = body.split("\n")[0];
      const ul = el("ul", "cards");
      for (const c of meta.cards) {
        const card = el("li", "card" + (c.status === "did_not_happen" ? " zero" : ""));
        card.dataset.kind = c.kind;
        const kind = kindLabels[c.kind] || "Entry";
        const b = el("button", "card-btn");
        b.type = "button";
        b.setAttribute("aria-label", `Fix ${kind}: ${c.line}${c.day ? ", " + c.day : ""}`);
        b.appendChild(el("span", "card-kind", kind));
        b.appendChild(el("span", "card-line", detail(c.kind, c.line)));
        if (c.day && !head.includes(c.day)) b.appendChild(el("span", "card-day", c.day));
        b.appendChild(el("span", "card-go", "Fix"));
        b.addEventListener("click", () => openEntry(c.entry));
        card.appendChild(b);
        ul.appendChild(card);
      }
      bubble.appendChild(ul);
    }
    if (meta.question) {
      li.classList.add("asks");
      const box = el("div", "options closed"); // opened by refreshOptions once it is the open question
      box.dataset.q = meta.question.id;
      for (const o of meta.question.options) {
        const b = el("button", "btn option", o.label);
        b.type = "button";
        b.dataset.q = meta.question.id;
        b.addEventListener("pointerdown", (e) => e.preventDefault()); // keep focus: no layout shift under the tap
        b.addEventListener("click", () => {
          if (openQ !== meta.question.id) return;
          send(o.label, { answer_to: meta.question.id, option_id: o.id });
          answered.add(meta.question.id);
          openQ = null;
          refreshOptions();
        });
        box.appendChild(b);
      }
      li.appendChild(box);
    }
    return li;
  }

  function refreshOptions() {
    let opened = false;
    for (const b of thread.querySelectorAll("button.option")) {
      const live = Number(b.dataset.q) === openQ && !answered.has(openQ);
      b.disabled = !live;
      const box = b.closest(".options");
      if (live && box.classList.contains("closed")) opened = true;
      box.classList.toggle("closed", !live);
    }
    return opened;
  }

  function addMessage(m) {
    if (shown.has(m.id)) return;
    if (m.dir === "in" && m.client_id) {
      const p = thread.querySelector(`li.pending[data-cid="${CSS.escape(m.client_id)}"]`);
      if (p) p.remove();
    }
    const li = renderMessage(m);
    shown.set(m.id, li);
    const firstPending = thread.querySelector("li.pending, li.local");
    thread.insertBefore(li, firstPending);
    lastId = Math.max(lastId, m.id);
  }

  function renderPending(item, state) {
    let li = thread.querySelector(`li.pending[data-cid="${CSS.escape(item.client_id)}"]`);
    if (!li) {
      li = el("li", "msg me pending");
      li.dataset.cid = item.client_id;
      li.appendChild(el("div", "bubble", item.body));
      li.appendChild(el("div", "status", ""));
      thread.appendChild(li);
    }
    li.querySelector(".status").textContent = state;
    li.classList.toggle("failed", state.startsWith("not sent"));
    li.classList.toggle("waiting", state !== "sending" && state !== "sent");
    return li;
  }

  function localNote(text) {
    const li = el("li", "msg fl local");
    li.appendChild(el("div", "bubble", text));
    thread.appendChild(li);
  }

  // While she is at the bottom, stay there through any layout change: a reply, chips,
  // typing dots, the tab bar or the keyboard. A safety message, or a long reply with
  // no question, keeps its first line in view.
  const chatPane = $("pane-chat");
  let pinned = true;
  chatPane.addEventListener("scroll", () => {
    pinned = chatPane.scrollHeight - chatPane.scrollTop - chatPane.clientHeight < 64;
  }, { passive: true });

  function stick() {
    if (!pinned || chatPane.hidden) return;
    const bottom = chatPane.scrollHeight - chatPane.clientHeight;
    const mine = thread.querySelectorAll("li.me");
    const reply = [];
    for (let n = mine.length ? mine[mine.length - 1].nextElementSibling : null; n; n = n.nextElementSibling) {
      if (n.classList.contains("fl")) reply.push(n);
    }
    const safety = reply.find((n) => n.classList.contains("alert"));
    const asks = reply.some((n) => n.querySelector(".options:not(.closed)"));
    const anchor = safety || (!asks && reply[0]);
    chatPane.scrollTop = anchor ? Math.min(bottom, anchor.offsetTop - 12) : bottom;
  }

  function scrollDown(force) {
    if (force) pinned = true;
    requestAnimationFrame(stick);
  }

  if ("ResizeObserver" in window) {
    const ro = new ResizeObserver(() => stick());
    ro.observe(chatPane);
    ro.observe(thread);
    ro.observe($("typing"));
  }

  // -------------------------------------------------------------- outbox
  function send(body, extra) {
    const text = (body || "").trim();
    if (!text) return;
    const item = Object.assign({ client_id: uuid(), body: text, composed_at: new Date().toISOString() }, extra || {});
    outbox.push(item);
    save("outbox", outbox);
    lastSentAt = Date.now();
    renderPending(item, navigator.onLine ? "sending" : "waiting to send");
    if (!navigator.onLine && !offlineNoted) {
      localNote("saved on this phone. i'll file it when you're back online.");
      offlineNoted = true;
    }
    scrollDown(true);
    flush();
  }

  let flushing = false;
  async function flush() {
    if (flushing) return;
    flushing = true;
    try {
      while (outbox.length) {
        const item = outbox[0];
        let res;
        try {
          res = await fetch(api("/messages"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(item) });
        } catch (e) {
          renderPending(item, "waiting to send");
          setNet(false);
          if (!offlineNoted) { localNote("saved on this phone. i'll file it when you're back online."); offlineNoted = true; }
          break;
        }
        setNet(true);
        if (res.ok) {
          outbox.shift();
          save("outbox", outbox);
          renderPending(item, "sent");
          busy = true;
          showTyping();
        } else if (res.status >= 400 && res.status < 500) {
          outbox.shift();
          save("outbox", outbox);
          const why = { empty: "it was empty", too_long: "it's over 4,000 characters. send it in two parts", client_id_reused: "it clashed with another text" };
          let code = "";
          try { code = (await res.json()).error; } catch (e) { /* no body */ }
          renderPending(item, "not sent: " + (why[code] || "the server refused it"));
        } else {
          renderPending(item, "waiting to send");
          break;
        }
      }
      if (!outbox.length && offlineNoted) {
        // everything is filed: the "saved on this phone" note is no longer true
        for (const li of thread.querySelectorAll("li.local")) li.remove();
        offlineNoted = false;
      }
    } finally {
      flushing = false;
    }
    poll();
  }

  // ---------------------------------------------------------------- poll
  let polling = false;
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      const after = synced ? lastId : 0;
      const res = await fetch(api(`/thread?after=${after}`), { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const data = await res.json();
      setNet(true);
      if (!synced) {
        for (const li of thread.querySelectorAll("li:not(.pending):not(.local)")) li.remove();
        shown.clear();
        lastId = 0;
        synced = true;
      }
      const fresh = data.messages.length > 0;
      for (const m of data.messages) addMessage(m);
      if (fresh) {
        cache = cache.filter((m) => m.id < (data.messages[0] && data.messages[0].id)).concat(data.messages).slice(-300);
        save("thread", cache);
        scrollDown(false);
        if (!$("pane-log").hidden) loadLog();
        if (!$("pane-visit").hidden) loadVisit();
      }
      openQ = data.open_question;
      save("openq", openQ);
      $("reader").hidden = data.reader !== "rules";
      busy = data.busy;
      // a question's answers can open a poll after its bubble arrives: bring them into view too
      refreshOptions();
      scrollDown(false);
      showTyping();
    } catch (e) {
      if (!navigator.onLine) setNet(false);
    } finally {
      polling = false;
    }
  }

  function showTyping() {
    $("typing").hidden = !(busy || outbox.length && navigator.onLine);
  }

  function setNet(online) {
    $("net").hidden = online;
    if (online) offlineNoted = false;
  }

  async function loop() {
    if (!document.hidden) {
      if (outbox.length) flush();
      else await poll();
    }
    setTimeout(loop, busy || outbox.length ? 900 : 4000);
  }

  // ---------------------------------------------------------------- sheet
  const sheet = $("sheet");
  const scrim = $("scrim");
  let sheetReturn = null;
  function openSheet(title) {
    sheetReturn = document.activeElement;
    $("sheet-title").textContent = title;
    const body = $("sheet-body");
    body.replaceChildren();
    sheet.hidden = false;
    scrim.hidden = false;
    $("sheet-close").focus();
    return body;
  }
  function closeSheet() {
    sheet.hidden = true;
    scrim.hidden = true;
    if (sheetReturn && sheetReturn.focus) sheetReturn.focus();
  }
  $("sheet-close").addEventListener("click", closeSheet);
  scrim.addEventListener("click", closeSheet);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !sheet.hidden) closeSheet(); });

  async function openEntry(id) {
    const body = openSheet("Fix this entry");
    body.appendChild(el("p", "muted", "Loading..."));
    let data;
    try {
      const r = await fetch(api(`/entries/${id}`), { cache: "no-store" });
      if (!r.ok) throw new Error();
      data = await r.json();
    } catch (e) {
      body.replaceChildren(el("p", "muted", "This needs a connection. Your texts are safe; try again when you're online."));
      return;
    }
    const e = data.entry;
    body.replaceChildren();
    const head = el("div", "entry-head");
    head.appendChild(el("div", "entry-line", e.line));
    head.appendChild(el("div", "entry-day", e.status === "retracted" ? "removed from the log" : e.day));
    body.appendChild(head);
    if (e.sources && e.sources.length) {
      const q = el("blockquote", "entry-words");
      q.textContent = e.sources.map((s) => s.text).join(" ... ");
      body.appendChild(q);
    }
    const edit = async (action, value) => {
      const r = await fetch(api(`/entries/${id}/edit`), { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rev: e.rev, action, value }) }).catch(() => null);
      if (!r) { alertIn(body, "No connection. Nothing changed."); return; }
      if (r.status === 409) { alertIn(body, "This entry changed since you opened it. Showing the latest."); setTimeout(() => openEntry(id), 900); return; }
      if (!r.ok) {
        const err = await r.json().then((x) => x && x.error).catch(() => null);
        alertIn(body, err === "bad_length" ? "I couldn't read that length. Try '2 min' or '40 sec'."
          : err === "bad_time" ? "I couldn't read that time." : "That change wasn't allowed.");
        return;
      }
      closeSheet();
      poll();
      loadLog();
    };
    if (e.status === "retracted") {
      body.appendChild(button("Put it back in the log", () => edit("restore")));
    } else {
      if (e.certainty === "unsure" || (e.kind === "med" && !e.confirmed)) {
        body.appendChild(button(e.kind === "med" ? "Confirm this medicine change" : "Yes, it was a seizure", () => edit("confirm"), "primary"));
      }
      body.appendChild(el("h4", "", "What it was"));
      const kinds = el("div", "chips kinds");
      for (const [k, label] of Object.entries(kindLabels)) {
        if (k === "dose_event" || k === "med") continue;
        const b = button(label, () => edit("kind", k), k === e.kind ? "chip on" : "chip");
        b.setAttribute("aria-pressed", String(k === e.kind));
        kinds.appendChild(b);
      }
      body.appendChild(kinds);
      if (e.kind === "seizure" || e.kind === "fall") {
        body.appendChild(el("h4", "", "How many"));
        const row = el("div", "row");
        const n = el("input", "num");
        n.type = "number"; n.min = "0"; n.max = "50"; n.inputMode = "numeric";
        n.value = e.count == null ? "" : String(e.count);
        n.setAttribute("aria-label", "How many");
        row.appendChild(n);
        row.appendChild(button("Save count", () => n.value !== "" && edit("count", Number(n.value))));
        body.appendChild(row);
      }
      if (e.kind === "seizure" && e.count !== 0) {
        body.appendChild(el("h4", "", "How long"));
        const lrow = el("div", "row");
        const len = el("input", "length");
        len.type = "text"; len.placeholder = "2 min"; len.maxLength = 60;
        len.value = e.length || "";
        len.setAttribute("aria-label", "How long");
        lrow.appendChild(len);
        lrow.appendChild(button("Save length", () => edit("length", len.value.trim())));
        body.appendChild(lrow);
      }
      body.appendChild(el("h4", "", "Day"));
      const row = el("div", "row");
      const d = el("input", "date");
      d.type = "date";
      d.value = e.date || "";
      d.max = todayISO();
      d.setAttribute("aria-label", "Day");
      row.appendChild(d);
      row.appendChild(button("Save day", () => d.value && edit("day", d.value)));
      body.appendChild(row);
      body.appendChild(el("h4", "", "Time of day"));
      const parts = el("div", "chips");
      for (const [p, label] of [["early_morning", "Early morning"], ["morning", "Morning"], ["midday", "Midday"], ["afternoon", "Afternoon"], ["evening", "Evening"], ["night", "Night"]]) {
        parts.appendChild(button(label, () => edit("part", p), p === e.part ? "chip on" : "chip"));
      }
      body.appendChild(parts);
      if (e.date) {
        const trow = el("div", "row");
        const t = el("input", "time");
        t.type = "time";
        t.value = e.time || "";
        t.setAttribute("aria-label", "Clock time");
        trow.appendChild(t);
        trow.appendChild(button("Save time", () => t.value && edit("time", t.value)));
        body.appendChild(trow);
      }
      body.appendChild(button("Remove from the log", () => edit("remove"), "danger"));
    }
    if (data.history.length > 1) {
      body.appendChild(el("h4", "", "History"));
      const ol = el("ol", "history");
      for (const h of data.history) {
        const how = { turn: "from a text", answer: "from an answer", edit: "fixed in the app", undo: "undo", seed: "from a text" }[h.how] || h.how;
        ol.appendChild(el("li", "", `${h.status === "retracted" ? "removed" : h.line} (${h.day}) - ${how}`));
      }
      body.appendChild(ol);
    }
  }

  function button(label, fn, cls) {
    const b = el("button", "btn " + (cls || ""), label);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  }
  function alertIn(body, text) { const p = el("p", "warn", text); body.prepend(p); }
  function todayISO() {
    const d = new Date();
    if (d.getHours() < 4) d.setDate(d.getDate() - 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  // ------------------------------------------------------------------ log
  async function loadLog() {
    const box = $("log");
    let data;
    try {
      const r = await fetch(api("/log"), { cache: "no-store" });
      if (!r.ok) throw new Error();
      data = await r.json();
      save("log", data);
    } catch (e) {
      data = load("log", null);
      if (!data) { box.replaceChildren(el("p", "muted", "The log needs a connection the first time.")); return; }
    }
    lastLog = data;
    drawLog();
  }

  // Log filter: all, seizures (with "no seizures" days), or medicines and doses
  const FILTERS = { all: () => true, seizure: (e) => e.kind === "seizure", med: (e) => e.kind === "med" || e.kind === "dose_event" };
  let logFilter = load("filter", "all");
  if (!FILTERS[logFilter]) logFilter = "all";
  let lastLog = null;
  for (const b of document.querySelectorAll(".seg-btn[data-filter]")) {
    b.addEventListener("click", () => { logFilter = b.dataset.filter; save("filter", logFilter); markFilter(); drawLog(); });
  }
  function markFilter() {
    for (const b of document.querySelectorAll(".seg-btn[data-filter]")) b.setAttribute("aria-pressed", String(b.dataset.filter === logFilter));
  }
  markFilter();

  const DAY_CAP = 4, DAYS_CAP = 7;   // the rest sits behind "+ N more"
  const openDays = new Set();
  let logAll = false;
  function drawLog() {
    const box = $("log");
    const data = lastLog;
    if (!data) return;
    const keep = FILTERS[logFilter];
    box.replaceChildren();
    const group = (label, all, cls) => {
      const entries = all.filter(keep);
      if (!entries.length) return;
      const sec = el("section", "day" + (cls ? " " + cls : ""));
      sec.appendChild(el("h3", "", label));
      const ul = el("ul", "entries");
      for (const e of entries) {
        const li = el("li");
        const b = el("button", "entry" + (e.note_reason ? " muted-entry" : "") + (e.certainty === "unsure" ? " unsure" : "")
          + (e.kind === "seizure" && e.count === 0 ? " zero" : ""));
        b.type = "button";
        b.dataset.kind = e.kind;
        b.appendChild(el("span", "card-kind", kindLabels[e.kind] || "Entry"));
        b.appendChild(el("span", "entry-text", detail(e.kind, e.line)));
        b.addEventListener("click", () => openEntry(e.id));
        li.appendChild(b);
        ul.appendChild(li);
      }
      sec.appendChild(ul);
      if (entries.length > DAY_CAP + 1) {
        [...ul.children].slice(DAY_CAP).forEach((li) => li.classList.add("extra"));
        if (openDays.has(label)) sec.classList.add("open");
        const more = el("button", "more-btn", sec.classList.contains("open") ? "Show less" : `+ ${entries.length - DAY_CAP} more`);
        more.type = "button";
        more.addEventListener("click", () => {
          const open = sec.classList.toggle("open");
          if (open) openDays.add(label); else openDays.delete(label);
          more.textContent = open ? "Show less" : `+ ${entries.length - DAY_CAP} more`;
        });
        sec.appendChild(more);
      }
      if (!cls && ++shown > DAYS_CAP) sec.classList.add("old");
      box.appendChild(sec);
    };
    let shown = 0;
    if (data.undated.length) group("No date yet", data.undated, "undated");
    for (const d of data.days) group(d.label, d.entries);
    box.classList.toggle("all", logAll);
    if (shown > DAYS_CAP) {
      const older = el("button", "more-btn", logAll ? "Show fewer days" : `+ ${shown - DAYS_CAP} earlier days`);
      older.type = "button";
      older.addEventListener("click", () => { logAll = !logAll; drawLog(); });
      box.appendChild(older);
    }
    if (!data.days.length && !data.undated.length) box.appendChild(el("p", "muted", "Nothing saved yet. Text Florence how the day went."));
    else if (!box.childElementCount) box.appendChild(el("p", "muted", logFilter === "seizure" ? "No seizures saved." : "No medicines saved."));
  }

  // ---------------------------------------------------------------- visit
  let visitDays = load("days", 28);
  function markDays() {
    for (const b of document.querySelectorAll(".seg-btn[data-days]")) b.setAttribute("aria-pressed", String(Number(b.dataset.days) === visitDays));
  }
  for (const b of document.querySelectorAll(".seg-btn[data-days]")) {
    b.addEventListener("click", () => { visitDays = Number(b.dataset.days); save("days", visitDays); markDays(); loadVisit(); });
  }
  markDays();
  $("btn-csv").href = api("/export.csv");

  async function loadVisit() {
    const box = $("visit");
    const status = $("visit-status");
    try {
      const r = await fetch(api(`/onepager?days=${visitDays}`), { cache: "no-store" });
      if (!r.ok) throw new Error();
      const html = await r.text();
      box.innerHTML = html; // rendered by the server with escaping on
      save("visit", { html, at: new Date().toISOString() });
      status.hidden = true;
    } catch (e) {
      const c = load("visit", null);
      if (c) {
        box.innerHTML = c.html;
        const asof = box.querySelector(".onepager") && box.querySelector(".onepager").dataset.asof;
        status.textContent = `Offline copy, as of ${asof || "the last time it opened"}.`;
        status.hidden = false;
      } else {
        status.textContent = "The visit page needs a connection the first time.";
        status.hidden = false;
      }
    }
  }

  function showSources(node) {
    let src = [];
    try { src = JSON.parse(node.dataset.src || "[]"); } catch (e) { src = []; }
    const body = openSheet("Where this came from");
    if (!src.length) { body.appendChild(el("p", "muted", "No texts behind this line.")); return; }
    const ul = el("ul", "sources");
    for (const s of src) {
      const li = el("li");
      li.appendChild(el("q", "", s.text));
      if (s.at) li.appendChild(el("span", "src-at", s.at));
      ul.appendChild(li);
    }
    body.appendChild(ul);
    body.appendChild(el("p", "muted", "Only the part of each text behind this line is shown."));
  }

  // A blank day on the strip opens Chat with the day typed in; she writes what happened and sends it herself.
  function fillDay(n) {
    showTab("chat");
    $("box").value = n.dataset.fill;
    grow();
    $("box").focus();
    $("box").setSelectionRange($("box").value.length, $("box").value.length);
  }
  $("visit").addEventListener("click", (e) => {
    const m = e.target.closest(".more-btn");
    if (m) {
      const open = m.closest(".clip").classList.toggle("open");
      if (m.dataset.more === "sz") m.closest(".onepager").classList.toggle("sz-open", open);
      m.textContent = open ? "Show less" : m.dataset.label;
      return;
    }
    const f = e.target.closest(".op-day[data-fill]");
    if (f) return fillDay(f);
    const n = e.target.closest(".has-src");
    if (n) showSources(n);
  });
  $("visit").addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const f = e.target.closest(".op-day[data-fill]");
    if (f) { e.preventDefault(); return fillDay(f); }
    const n = e.target.closest(".has-src");
    if (n) { e.preventDefault(); showSources(n); }
  });
  $("btn-print").addEventListener("click", () => window.print());
  $("btn-share").addEventListener("click", async () => {
    const op = $("visit").querySelector(".onepager");
    if (!op || !op.dataset.share) return;
    const url = location.origin + op.dataset.share;
    try { await navigator.clipboard.writeText(url); $("btn-share").textContent = "Copied"; }
    catch (e) { window.prompt("Read-only link to this page:", url); }
    setTimeout(() => { $("btn-share").textContent = "Share"; }, 2000);
  });

  // ----------------------------------------------------------------- tabs
  function showTab(name) {
    for (const t of document.querySelectorAll(".tabs [role=tab]")) {
      const on = t.dataset.tab === name;
      t.setAttribute("aria-selected", String(on));
      $("pane-" + t.dataset.tab).hidden = !on;
    }
    $("composer").hidden = name !== "chat";
    document.body.dataset.tab = name;
    if (name === "chat") requestAnimationFrame(grow);
    if (name === "log") loadLog();
    if (name === "visit") loadVisit();
    if (name === "chat") scrollDown(true);
    save("tab", name);
  }
  for (const t of document.querySelectorAll(".tabs [role=tab]")) t.addEventListener("click", () => showTab(t.dataset.tab));

  // ------------------------------------------------------------- composer
  const box = $("box");
  box.value = load("draft", "");
  const grow = () => {
    box.style.height = "auto";
    const want = Math.ceil(box.scrollHeight + box.offsetHeight - box.clientHeight);
    box.style.height = Math.min(want, 140) + "px";
    box.style.overflowY = want > 140 ? "auto" : "hidden";
  };
  box.addEventListener("input", () => { save("draft", box.value); grow(); });
  requestAnimationFrame(grow);
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && window.matchMedia("(pointer: fine)").matches) {
      e.preventDefault();
      $("composer").requestSubmit();
    }
  });
  // keep the keyboard up: a blur would bring the tab bar back and move the button mid-tap
  $("send").addEventListener("pointerdown", (e) => { if (document.activeElement === box) e.preventDefault(); });
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = box.value;
    if (!t.trim()) return;
    box.value = "";
    save("draft", "");
    grow();
    send(t);
  });

  window.addEventListener("online", () => { setNet(true); flush(); });
  window.addEventListener("offline", () => setNet(false));
  document.addEventListener("visibilitychange", () => { if (!document.hidden) flush(); });

  // ----------------------------------------------------------------- boot
  openQ = load("openq", null);
  for (const item of outbox) if (item.answer_to) answered.add(item.answer_to);
  for (const m of cache) addMessage(m);
  for (const item of outbox) renderPending(item, navigator.onLine ? "sending" : "waiting to send");
  refreshOptions();
  setNet(navigator.onLine);
  const deep = location.hash.slice(1);
  showTab(["chat", "log", "visit"].includes(deep) ? deep : (load("tab", "chat") === "visit" && !navigator.onLine ? "visit" : "chat"));
  scrollDown(true);
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
  flush();
  loop();
})();
