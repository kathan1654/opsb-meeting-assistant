/* OPSB Meeting Assistant — frontend logic (vanilla JS, no external dependencies) */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const els = {
    yearFilter: $("#yearFilter"),
    scope: $("#scope"),
    meetingList: $("#meetingList"),
    meetingCount: $("#meetingCount"),
    lastUpdated: $("#lastUpdated"),
    welcome: $("#welcome"),
    conversation: $("#conversation"),
    composer: $("#composer"),
    question: $("#question"),
    askBtn: $("#askBtn"),
  };

  const state = { year: "", meetingId: "", meetings: [], pending: false, ws: null, statusEl: null };

  // ─── Helpers ───
  const escapeHtml = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const fmtDate = (iso) => {
    if (!iso) return "";
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString("en-CA", { year: "numeric", month: "long", day: "numeric" });
  };

  function renderMarkdown(text, sources) {
    const byN = Object.fromEntries((sources || []).map((s) => [String(s.n), s]));
    const inline = (s) =>
      escapeHtml(s)
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/(^|[^*])\*(?!\s)(.+?)\*(?!\*)/g, "$1<em>$2</em>")
        .replace(/\[(\d+)\]/g, (m, n) => {
          const src = byN[n];
          if (!src) return "";
          const title = `${src.meeting} — ${fmtDate(src.date)} at ${src.timestamp}`;
          return `<a class="cite" href="${escapeHtml(src.url)}" target="_blank" rel="noopener" title="${escapeHtml(title)}" aria-label="Source ${n}: ${escapeHtml(title)}">${n}</a>`;
        });

    const lines = String(text || "").split(/\r?\n/);
    let html = "", list = null, para = [];
    const flushPara = () => { if (para.length) { html += `<p>${inline(para.join(" "))}</p>`; para = []; } };
    const closeList = () => { if (list) { html += `</${list}>`; list = null; } };

    for (const raw of lines) {
      const line = raw.trim();
      const ul = line.match(/^[-*•]\s+(.*)/);
      const ol = line.match(/^\d+[.)]\s+(.*)/);
      if (ul || ol) {
        flushPara();
        const type = ul ? "ul" : "ol";
        if (list !== type) { closeList(); html += `<${type}>`; list = type; }
        html += `<li>${inline((ul || ol)[1])}</li>`;
      } else if (!line) {
        flushPara(); closeList();
      } else {
        closeList();
        para.push(line.replace(/^#+\s*/, ""));
      }
    }
    flushPara(); closeList();
    return html;
  }

  function scrollToEnd() {
    window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
  }

  // ─── Filters & meetings ───
  async function loadStats() {
    try {
      const res = await fetch("/api/stats");
      const data = await res.json();
      for (const y of data.years || []) {
        const b = document.createElement("button");
        b.type = "button";
        b.setAttribute("role", "radio");
        b.setAttribute("aria-checked", "false");
        b.dataset.year = String(y);
        b.textContent = y;
        els.yearFilter.appendChild(b);
      }
      if (data.last_updated) {
        const d = new Date(data.last_updated);
        els.lastUpdated.textContent = `Recordings last updated ${d.toLocaleDateString("en-CA", { year: "numeric", month: "long", day: "numeric" })}.`;
      }
    } catch { /* non-fatal */ }
  }

  async function loadMeetings() {
    els.meetingList.innerHTML = '<li class="muted">Loading meetings…</li>';
    try {
      const res = await fetch(`/api/meetings?year=${encodeURIComponent(state.year)}`);
      const data = await res.json();
      state.meetings = data.meetings || [];
    } catch {
      state.meetings = [];
    }
    if (state.meetingId && !state.meetings.some((m) => m.id === state.meetingId)) state.meetingId = "";
    renderMeetings();
    renderScope();
  }

  function renderMeetings() {
    els.meetingCount.textContent = state.meetings.length;
    if (!state.meetings.length) {
      els.meetingList.innerHTML = '<li class="muted" style="padding:8px 0">No meetings available for this selection yet.</li>';
      return;
    }
    els.meetingList.innerHTML = state.meetings
      .map(
        (m) => `<li><button type="button" class="meeting" data-id="${escapeHtml(m.id)}" aria-pressed="${m.id === state.meetingId}"
          title="Limit questions to this meeting">
          <div class="meeting__date">${escapeHtml(fmtDate(m.date))}</div>
          <div class="meeting__title">${escapeHtml(m.title)}</div>
          <div class="meeting__dur">${escapeHtml(m.duration)} &middot; <a href="${escapeHtml(m.url)}" target="_blank" rel="noopener">Watch</a></div>
        </button></li>`
      )
      .join("");
  }

  function renderScope() {
    const m = state.meetings.find((x) => x.id === state.meetingId);
    els.scope.innerHTML = m
      ? `<span class="scope__label">Only: ${escapeHtml(fmtDate(m.date))}</span><button type="button" class="scope__clear" id="clearScope">Clear</button>`
      : `<span class="scope__label">${state.year ? `All ${escapeHtml(state.year)} meetings` : "All meetings"}</span>`;
  }

  els.yearFilter.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-year]");
    if (!btn) return;
    state.year = btn.dataset.year;
    els.yearFilter.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b === btn)));
    loadMeetings();
  });

  els.meetingList.addEventListener("click", (e) => {
    if (e.target.closest("a")) return; // "Watch" link
    const btn = e.target.closest(".meeting");
    if (!btn) return;
    state.meetingId = state.meetingId === btn.dataset.id ? "" : btn.dataset.id;
    renderMeetings();
    renderScope();
    els.question.focus();
  });

  els.scope.addEventListener("click", (e) => {
    if (e.target.id === "clearScope") { state.meetingId = ""; renderMeetings(); renderScope(); }
  });

  // ─── Conversation ───
  function addUser(text) {
    const div = document.createElement("div");
    div.className = "msg msg--user";
    div.textContent = text;
    els.conversation.appendChild(div);
  }

  function setStatus(text) {
    if (!state.statusEl) {
      state.statusEl = document.createElement("div");
      state.statusEl.className = "status";
      state.statusEl.setAttribute("role", "status");
      els.conversation.appendChild(state.statusEl);
    }
    state.statusEl.innerHTML = `<span class="status__bar" aria-hidden="true"></span><span>${escapeHtml(text)}…</span>`;
    scrollToEnd();
  }

  function clearStatus() {
    state.statusEl?.remove();
    state.statusEl = null;
  }

  function addAnswer({ text, sources, grounded }) {
    const div = document.createElement("article");
    div.className = "msg msg--assistant" + (grounded ? "" : " is-ungrounded");
    let html = `<div class="msg__label">Answer</div><div class="msg__body">${renderMarkdown(text, sources)}</div>`;
    if (sources?.length) {
      html += `<section class="sources"><h3 class="sources__title">Sources from meeting recordings</h3>`;
      for (const s of sources) {
        html += `<div class="source"><span class="source__n">[${s.n}]</span><div>
          <div class="source__head"><a href="${escapeHtml(s.url)}" target="_blank" rel="noopener">${escapeHtml(s.meeting)}</a></div>
          <div class="source__meta">${escapeHtml(fmtDate(s.date))} &middot; at ${escapeHtml(s.timestamp)}${s.speakers ? ` &middot; ${escapeHtml(s.speakers)}` : ""}</div>
          ${s.excerpt ? `<details><summary>Show transcript excerpt</summary><blockquote>${escapeHtml(s.excerpt)}${s.excerpt.length >= 400 ? "…" : ""}</blockquote></details>` : ""}
        </div></div>`;
      }
      html += `</section>`;
    }
    div.innerHTML = html;
    els.conversation.appendChild(div);
    scrollToEnd();
  }

  function addError(text) {
    const div = document.createElement("div");
    div.className = "msg msg--error";
    div.setAttribute("role", "alert");
    div.textContent = text;
    els.conversation.appendChild(div);
    scrollToEnd();
  }

  function setPending(p) {
    state.pending = p;
    els.askBtn.disabled = p;
    els.question.disabled = p;
    if (!p) els.question.focus();
  }

  // ─── WebSocket ───
  function connect() {
    return new Promise((resolve, reject) => {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) return resolve(state.ws);
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws/chat`);
      ws.onopen = () => { state.ws = ws; resolve(ws); };
      ws.onerror = () => reject(new Error("connection failed"));
      ws.onclose = () => {
        if (state.pending) { clearStatus(); addError("The connection was interrupted. Please ask again."); setPending(false); }
        state.ws = null;
      };
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === "status") setStatus(msg.text);
        else if (msg.type === "answer") { clearStatus(); addAnswer(msg); setPending(false); }
        else if (msg.type === "error") { clearStatus(); addError(msg.text); setPending(false); }
      };
    });
  }

  async function ask(question) {
    question = question.trim();
    if (!question || state.pending) return;
    els.welcome.hidden = true;
    addUser(question);
    setPending(true);
    setStatus("Connecting");
    try {
      const ws = await connect();
      ws.send(JSON.stringify({
        type: "ask",
        question,
        years: state.year ? [Number(state.year)] : [],
        meeting_id: state.meetingId,
      }));
    } catch {
      clearStatus();
      addError("Unable to reach the assistant. Please check your connection and try again.");
      setPending(false);
    }
  }

  els.composer.addEventListener("submit", (e) => {
    e.preventDefault();
    const q = els.question.value;
    els.question.value = "";
    els.question.style.height = "auto";
    ask(q);
  });

  els.question.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); els.composer.requestSubmit(); }
  });
  els.question.addEventListener("input", () => {
    els.question.style.height = "auto";
    els.question.style.height = Math.min(els.question.scrollHeight, 180) + "px";
  });

  document.querySelectorAll(".suggestion").forEach((b) => b.addEventListener("click", () => ask(b.textContent)));

  loadStats();
  loadMeetings();
})();
