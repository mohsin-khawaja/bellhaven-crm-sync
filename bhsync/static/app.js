/* Bellhaven CRM Sync review app: progressive enhancement over server-rendered pages.
   Without JavaScript every link and form still works; with it you get instant filtering, a side
   drawer, keyboard review, batch selection and read-only CRM checks. Nothing here writes to the
   CRM on its own: a write always needs a click on Approve, or Enter on an armed Approve button. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  const ICON = {
    tick: '<svg class="ic" width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.5 6.4 5 8.8 9.6 3.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    warn: '<svg class="ic" width="10" height="10" viewBox="0 0 10 10" fill="none" aria-hidden="true"><path d="M5 1.2 9.2 8.6H0.8L5 1.2Z" stroke="currentColor" stroke-width="1.1" stroke-linejoin="round"/><path d="M5 4.1v1.8" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/><circle cx="5" cy="7.1" r="0.5" fill="currentColor"/></svg>',
    spin: '<svg class="ic spin" width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true"><circle cx="6" cy="6" r="4.6" stroke="currentColor" stroke-width="1.4" stroke-dasharray="16 8"/></svg>',
  };

  /* ── Theme ─────────────────────────────────────────────────────────────── */
  $("[data-theme-toggle]")?.addEventListener("click", () => {
    const next = !document.documentElement.classList.contains("dark");
    document.documentElement.classList.toggle("dark", next);
    try { localStorage.setItem("bhsync-theme", next ? "dark" : "light"); } catch (e) { /* private window */ }
  });

  /* ── Toasts: successes fade, errors stay until dismissed ───────────────── */
  const dismiss = (t) => { t.classList.add("leaving"); setTimeout(() => t.remove(), 220); };
  $$(".toast").forEach((t) => {
    $(".toast-x", t)?.addEventListener("click", () => dismiss(t));
    if (t.classList.contains("toast-ok")) setTimeout(() => dismiss(t), 7000);
  });

  /* ── Run pipeline: show progress, prevent double submits ──────────────── */
  $("[data-run-form]")?.addEventListener("submit", (e) => {
    e.currentTarget.classList.add("busy");
    const btn = $("button", e.currentTarget);
    setTimeout(() => { btn.disabled = true; }, 0);
  });

  /* ── Dialogs ───────────────────────────────────────────────────────────── */
  $$("[data-open-dialog]").forEach((b) => b.addEventListener("click", () => document.getElementById(b.dataset.openDialog)?.showModal()));
  document.addEventListener("click", (e) => { const c = e.target.closest("[data-close-dialog]"); if (c) c.closest("dialog")?.close(); });
  const dialogOpen = () => !!$("dialog[open]");

  /* ── URL state ─────────────────────────────────────────────────────────── */
  const params = new URLSearchParams(location.search);
  const setParam = (key, value) => {
    const p = new URLSearchParams(location.search);
    if (value) p.set(key, value); else p.delete(key);
    const qs = p.toString();
    history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
  };

  /* ── Filtering (queue, locations, activity) ────────────────────────────── */
  const root = $("[data-filter-root]");
  const table = root && root.dataset.table ? $(root.dataset.table) : null;
  const rows = table ? $$("tbody tr.row", table) : [];
  const noun = { queue: "proposal", locations: "location", activity: "event" }[table?.id] || "row";
  const groups = {};
  let query = "";
  const searchInput = $("[data-filter-q]");

  function applyFilters() {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    rows.forEach((r) => {
      let ok = words.every((w) => (r.dataset.q || "").includes(w));
      for (const [key, val] of Object.entries(groups)) if (val && r.dataset[key] !== val) ok = false;
      r.hidden = !ok;
      if (ok) shown++;
      else { const box = $("[data-select]", r); if (box) box.checked = false; }
    });
    const empty = table && $(".empty-row", table);
    if (empty) empty.hidden = shown !== 0;
    const count = $("[data-count]");
    if (count && table) count.textContent = shown === rows.length ? `${rows.length} ${noun}${rows.length === 1 ? "" : "s"}` : `Showing ${shown} of ${rows.length} ${noun}s`;
    setParam("q", query.trim());
    for (const [key, val] of Object.entries(groups)) setParam(key, val);
    const exp = $("[data-export]");
    if (exp) {
      const u = new URL(exp.href, location.origin);
      ["q", "kind", "lane"].forEach((k) => { const v = k === "q" ? query.trim() : groups[k]; if (v) u.searchParams.set(k, v); else u.searchParams.delete(k); });
      exp.href = u.pathname + u.search;
    }
    if (cursorRow && cursorRow.hidden) setCursor(null);
    refreshSelection();
  }

  if (root) {
    if (searchInput) {
      query = params.get("q") || searchInput.value || "";
      searchInput.value = query;
      searchInput.addEventListener("input", () => { query = searchInput.value; applyFilters(); });
    }
    $$("[data-filter-group]", root).forEach((g) => {
      const key = g.dataset.filterGroup;
      groups[key] = params.get(key) || "";
      $$(".chip", g).forEach((chip) => {
        chip.classList.toggle("active", chip.dataset.value === groups[key]);
        chip.setAttribute("aria-pressed", chip.dataset.value === groups[key]);
        chip.addEventListener("click", () => {
          groups[key] = groups[key] === chip.dataset.value ? "" : chip.dataset.value;
          $$(".chip", g).forEach((c) => { c.classList.toggle("active", c.dataset.value === groups[key]); c.setAttribute("aria-pressed", c.dataset.value === groups[key]); });
          applyFilters();
        });
      });
    });
    $$("[data-filter-select]", root).forEach((sel) => {
      const key = sel.dataset.filterSelect;
      groups[key] = params.get(key) || sel.value || "";
      sel.value = groups[key];
      sel.addEventListener("change", () => { groups[key] = sel.value; applyFilters(); });
    });
    $("[data-sort]", root)?.addEventListener("change", (e) => {
      const p = new URLSearchParams(location.search);
      p.set("sort", e.target.value);
      p.delete("open");
      location.search = p.toString();
    });
  }

  /* ── Queue: cursor, drawer, preflight, batch ───────────────────────────── */
  const queue = $("#queue");
  const drawer = $("[data-drawer]");
  const scrim = $("[data-scrim]");
  const drawerBody = $("[data-drawer-body]");
  let cursorRow = null;
  let openId = null;
  let loadSeq = 0;
  const checks = new Map(); // proposal id -> last preflight result, kept while the page is open

  const visibleRows = () => rows.filter((r) => !r.hidden);
  const rowFor = (id) => rows.find((r) => r.dataset.id === String(id));

  function setCursor(row, scroll = true) {
    cursorRow?.classList.remove("is-cursor");
    cursorRow = row;
    if (row) { row.classList.add("is-cursor"); if (scroll) row.scrollIntoView({ block: "nearest" }); }
  }

  function move(delta) {
    const vis = visibleRows();
    if (!vis.length) return;
    let i = vis.indexOf(cursorRow);
    i = i < 0 ? (delta > 0 ? 0 : vis.length - 1) : Math.min(vis.length - 1, Math.max(0, i + delta));
    setCursor(vis[i]);
    if (openId !== null) openDrawer(vis[i].dataset.id);
  }

  /* After a decision, land on the next pending proposal in the order you are working through. */
  function nextUrlAfter(id) {
    const vis = visibleRows();
    const i = vis.findIndex((r) => r.dataset.id === String(id));
    const pending = (r) => r.dataset.status === "pending" && r.dataset.id !== String(id);
    const next = vis.slice(i + 1).find(pending) || vis.slice(0, Math.max(i, 0)).find(pending);
    const p = new URLSearchParams(location.search);
    if (next) p.set("open", next.dataset.id); else p.delete("open");
    const qs = p.toString();
    return location.pathname + (qs ? "?" + qs : "");
  }

  async function openDrawer(id) {
    if (!drawer) return;
    const seq = ++loadSeq;
    openId = String(id);
    rows.forEach((r) => r.classList.toggle("is-open", r.dataset.id === openId));
    const row = rowFor(openId);
    if (row) setCursor(row);
    drawer.hidden = false;
    scrim.hidden = false;
    const skeleton = setTimeout(() => {
      if (seq === loadSeq) drawerBody.innerHTML = '<div class="drawer-loading">' + '<div class="skel"></div>'.repeat(8) + "</div>";
    }, 120);
    setParam("open", openId);
    try {
      const res = await fetch(`/proposals/${encodeURIComponent(openId)}/panel`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const html = await res.text();
      if (seq !== loadSeq) return;
      clearTimeout(skeleton);
      drawerBody.innerHTML = html;
      drawerBody.querySelector(".panel-body")?.scrollTo(0, 0);
      wirePanel(drawerBody, openId);
    } catch (err) {
      clearTimeout(skeleton);
      if (seq === loadSeq) drawerBody.innerHTML = `<div class="drawer-loading"><p class="err">Could not load #${esc(openId)}: ${esc(err.message)}</p></div>`;
    }
  }

  function closeDrawer() {
    if (!drawer || openId === null) return;
    loadSeq++;
    drawer.hidden = true;
    scrim.hidden = true;
    rows.forEach((r) => r.classList.remove("is-open"));
    openId = null;
    setParam("open", "");
    cursorRow?.focus?.();
  }
  scrim?.addEventListener("click", closeDrawer);

  queue?.addEventListener("click", (e) => {
    if (e.target.closest("input, button, select, label")) return;
    const a = e.target.closest("a");
    if (a && !a.hasAttribute("data-open")) return; // CRM / website links behave normally
    if (a && (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1)) return; // open in a new tab
    const row = e.target.closest("tr.row");
    if (!row) return;
    e.preventDefault();
    openDrawer(row.dataset.id);
  });

  /* Read-only CRM check: same preflight Approve runs first, without writing or changing status. */
  const CHECK_LABEL = { current: "Still current", changed: "Changed in CRM", error: "Check failed", decided: "Decided" };
  function markRow(id, r) {
    const cell = $("[data-check-cell]", rowFor(id) || document.createElement("tr"));
    if (!cell) return;
    if (r.state === "busy") { cell.className = "check check-busy"; cell.innerHTML = ICON.spin + " Checking…"; return; }
    cell.className = "check check-" + r.state;
    cell.title = r.message || "";
    cell.innerHTML = (r.state === "current" ? ICON.tick : ICON.warn) + " " + esc(CHECK_LABEL[r.state] || r.state);
  }

  async function fetchCheck(id, url) {
    markRow(id, { state: "busy" });
    let r;
    try {
      const res = await fetch(url || `/proposals/${encodeURIComponent(id)}/preflight`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      r = await res.json();
    } catch (err) {
      r = { state: "error", message: "Could not reach the review app: " + err.message, checked_at: "" };
    }
    checks.set(String(id), r);
    markRow(id, r);
    return r;
  }

  function showCheck(box, r) {
    const msg = $("[data-preflight-msg]", box);
    box.classList.remove("is-current", "is-changed", "is-error");
    box.classList.add("is-" + r.state);
    msg.innerHTML = `<b>${esc(CHECK_LABEL[r.state] || r.state)}.</b> ${esc(r.message)}${r.checked_at ? ` <span class="muted">(checked ${esc(r.checked_at)})</span>` : ""}`;
  }

  async function runPreflight(scope, id) {
    const box = $("[data-preflight]", scope);
    if (!box) return;
    const btn = $("[data-preflight-run]", box);
    btn.disabled = true;
    $("[data-preflight-msg]", box).innerHTML = ICON.spin + " Reading the CRM…";
    const r = await fetchCheck(id, box.dataset.url);
    btn.disabled = false;
    if (box.isConnected) showCheck(box, r);
  }

  function wirePanel(scope, id) {
    $("[data-close-drawer]", scope)?.addEventListener("click", closeDrawer);
    const next = $("[data-next]", scope);
    if (next && queue) next.value = nextUrlAfter(id);
    const form = $("[data-decide]", scope);
    form?.addEventListener("submit", (e) => {
      const btn = e.submitter;
      if (btn) btn.innerHTML = ICON.spin + (btn.hasAttribute("data-approve") ? " Writing to CRM…" : " Rejecting…");
      setTimeout(() => $$("button", form).forEach((b) => { b.disabled = true; }), 0);
    });
    const box = $("[data-preflight]", scope);
    if (box) {
      $("[data-preflight-run]", box).addEventListener("click", () => runPreflight(scope, id));
      if (checks.has(String(id))) showCheck(box, checks.get(String(id)));
    }
  }

  // Full-page proposal view gets the same panel behaviour.
  const pagePanel = !drawer && $("[data-panel]");
  if (pagePanel) wirePanel(pagePanel, pagePanel.dataset.pid);
  const panelScope = () => (openId !== null ? drawerBody : pagePanel || null);

  $("[data-preflight-all]")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const targets = visibleRows().filter((r) => r.dataset.status === "pending" || r.dataset.status === "failed");
    if (!targets.length) return;
    btn.disabled = true;
    const original = btn.innerHTML;
    let done = 0;
    const tally = { current: 0, changed: 0, error: 0 };
    const queueIds = targets.map((r) => r.dataset.id);
    const worker = async () => {
      while (queueIds.length) {
        const id = queueIds.shift();
        const r = await fetchCheck(id);
        tally[r.state] = (tally[r.state] || 0) + 1;
        btn.innerHTML = `${ICON.spin} Checked ${++done} of ${targets.length}`;
        if (openId === String(id)) { const box = $("[data-preflight]", drawerBody); if (box) showCheck(box, r); }
      }
    };
    await Promise.all([worker(), worker(), worker()]);
    btn.innerHTML = `${tally.changed || tally.error ? ICON.warn : ICON.tick} ${tally.current} current${tally.changed ? ` · ${tally.changed} changed` : ""}${tally.error ? ` · ${tally.error} failed` : ""}`;
    btn.disabled = false;
    setTimeout(() => { btn.innerHTML = original; }, 8000);
  });

  /* ── Batch selection ───────────────────────────────────────────────────── */
  const bar = $("[data-batchbar]");
  const selAll = $("[data-select-all]");
  const selectedRows = () => visibleRows().filter((r) => $("[data-select]", r)?.checked);

  function refreshSelection() {
    if (!bar) return;
    rows.forEach((r) => r.classList.toggle("is-selected", !!$("[data-select]", r)?.checked));
    const sel = selectedRows();
    bar.hidden = sel.length === 0;
    document.body.classList.toggle("has-batch", sel.length > 0);
    $("[data-sel-count]", bar).textContent = sel.length;
    $("[data-sel-writes]", bar).textContent = sel.reduce((n, r) => n + Number(r.dataset.writes || 0), 0);
    if (selAll) {
      const vis = visibleRows();
      selAll.checked = vis.length > 0 && sel.length === vis.length;
      selAll.indeterminate = sel.length > 0 && sel.length < vis.length;
    }
  }
  $$("[data-select]").forEach((b) => b.addEventListener("change", refreshSelection));
  selAll?.addEventListener("change", () => {
    visibleRows().forEach((r) => { const b = $("[data-select]", r); if (b) b.checked = selAll.checked; });
    refreshSelection();
  });
  $("[data-select-lane]")?.addEventListener("click", (e) => {
    const lane = e.currentTarget.dataset.selectLane;
    visibleRows().forEach((r) => { const b = $("[data-select]", r); if (b && r.dataset.lane === lane) b.checked = true; });
    refreshSelection();
  });
  $("[data-sel-clear]")?.addEventListener("click", () => { $$("[data-select]").forEach((b) => { b.checked = false; }); refreshSelection(); });

  const batchDialog = $("#batch-confirm");
  $$("[data-batch]").forEach((b) => b.addEventListener("click", () => {
    const action = b.dataset.batch;
    const sel = selectedRows();
    if (!sel.length || !batchDialog) return;
    const n = sel.length;
    const writes = sel.reduce((s, r) => s + Number(r.dataset.writes || 0), 0);
    const plural = n === 1 ? "proposal" : "proposals";
    $("[data-batch-action]", batchDialog).value = action;
    const back = new URLSearchParams(location.search);
    back.delete("open"); // land on the queue, not on a proposal the batch just decided
    $("[data-batch-next]", batchDialog).value = location.pathname + (back.toString() ? "?" + back : "");
    $("[data-batch-ids]", batchDialog).innerHTML = sel.map((r) => `<input type="hidden" name="ids" value="${esc(r.dataset.id)}">`).join("");
    $("[data-batch-title]", batchDialog).textContent = action === "approve" ? `Approve ${n} ${plural}?` : `Reject ${n} ${plural}?`;
    $("[data-batch-lead]", batchDialog).textContent = action === "approve"
      ? `Each one is re-checked against the CRM, written, then verified, exactly as if you approved it on its own. ${writes} CRM write${writes === 1 ? "" : "s"} in total.`
      : "Each one is logged as rejected and will not be proposed again. You can reopen any of them later.";
    $("[data-batch-list]", batchDialog).innerHTML = sel.map((r) =>
      `<li><span class="badge tone-${esc(r.dataset.tone)}"><span class="badge-dot"></span>${esc(r.dataset.laneLabel)}</span><span class="mono muted">#${esc(r.dataset.id)}</span><span class="grow" title="${esc(r.dataset.title)}">${esc(r.dataset.title)}</span></li>`).join("");
    const go = $("[data-batch-go]", batchDialog);
    go.className = "btn " + (action === "approve" ? "btn-primary" : "btn-reject");
    go.innerHTML = action === "approve" ? `${ICON.tick} Approve ${n} &amp; write to CRM` : `Reject ${n}`;
    go.disabled = false;
    batchDialog.showModal();
  }));
  $("[data-batch-form]")?.addEventListener("submit", (e) => {
    const go = $("[data-batch-go]", e.currentTarget);
    go.innerHTML = ICON.spin + " Working…";
    setTimeout(() => { go.disabled = true; }, 0);
  });

  /* ── Keyboard ──────────────────────────────────────────────────────────── */
  function arm(selector) {
    const scope = panelScope();
    const btn = scope && $(selector, scope);
    if (!btn) return;
    $$(".armed").forEach((b) => b.classList.remove("armed"));
    btn.classList.add("armed");
    btn.focus();
    btn.addEventListener("blur", () => btn.classList.remove("armed"), { once: true });
  }

  document.addEventListener("keydown", (e) => {
    const t = e.target;
    const typing = t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable;
    if (e.key === "Escape") {
      if (dialogOpen()) return; // the dialog closes itself
      if (typing) { t.blur(); return; }
      if ($(".armed")) { $(".armed").blur(); return; }
      closeDrawer();
      return;
    }
    if (typing || e.metaKey || e.ctrlKey || e.altKey || dialogOpen()) return;
    const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    switch (key) {
      case "/":
        if (searchInput) { e.preventDefault(); searchInput.focus(); searchInput.select(); }
        break;
      case "?":
        $("#shortcuts")?.showModal();
        break;
      case "j": case "ArrowDown":
        if (queue) { e.preventDefault(); move(1); }
        break;
      case "k": case "ArrowUp":
        if (queue) { e.preventDefault(); move(-1); }
        break;
      case "Enter": case "o":
        if (queue && cursorRow && openId === null && t.tagName !== "BUTTON" && t.tagName !== "A") { e.preventDefault(); openDrawer(cursorRow.dataset.id); }
        break;
      case "x":
        if (cursorRow) { const b = $("[data-select]", cursorRow); if (b) { b.checked = !b.checked; refreshSelection(); } }
        break;
      case "a":
        e.preventDefault(); arm("[data-approve]");
        break;
      case "r":
        e.preventDefault(); arm("[data-reject]");
        break;
      case "c": {
        const scope = panelScope();
        if (scope && $("[data-preflight]", scope)) runPreflight(scope, openId ?? pagePanel.dataset.pid);
        break;
      }
    }
  });

  /* ── Start ─────────────────────────────────────────────────────────────── */
  if (root) applyFilters();
  if (queue && params.get("open")) openDrawer(params.get("open"));
})();
