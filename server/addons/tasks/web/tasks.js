/* Reminders — the tasks addon's page (Dana.panel, static/dana.js), built like the phone's Reminders
 * (docs/design.md; android/DESIGN.md, "Reminders"):
 *
 *   - the place header: "Reminders" and one line ("1 late · 3 today · 12 open");
 *   - one input at the top ("Add a reminder…", Enter adds it; its time is set after, in the editor), with Undo;
 *   - the lists as filter chips (All, then each list with a dot in its colour) and "Edit lists";
 *   - the open reminders in the server's moment groups (Late · On waking · Today · Places & car · Later ·
 *     No moment), each a section of joined rows: a completion ring in the list's colour (warm when late), the
 *     title (its own direction), one line "when · list"; completing fills the ring, strikes the title, folds
 *     the row away and offers Undo; the finished ones folded at the end ("Done");
 *   - the editor: a side pane from 840 px, a bottom sheet below — the title, When (Tonight 20:00 / Tomorrow
 *     09:00 / another date and time, the due date), Moments (On waking / Arriving home / In the car, and a
 *     place the reminder already had), List, Priority, Notes; Save, and Delete with a confirm step.
 * Above the list the core Today strip (the morning briefing and the weekly-review banner), api.piece("today").
 *
 *   GET  /api/tasks · POST /api/tasks · PUT|DELETE /api/tasks/{id}
 *   GET  /api/task-groups · POST /api/task-groups · DELETE /api/task-groups/{id}
 *   GET  /api/zones (the user's zones: Settings → Zones)
 *
 * The pure part is tasks-core.js (DanaTasksCore; tests/test_web_tasks.mjs). docs/tasks-and-triggers.md, "Web".
 */
(() => {
  "use strict";
  let A = null;           // the page's api
  let C = null;           // DanaTasksCore
  let root = null;        // the page's <section>
  const S = {
    tasks: [], groups: [], zones: [],
    group: null,          // the list shown (an id), or null: every list
    selected: null,       // the task in the editor
    draft: null,          // the editor's state (DanaTasksCore.editorState), changed in place
    dirty: false,
    otherTime: false,     // "Another date and time" is open
    confirmDelete: false,
    dueOpen: false,       // the due date field is open (it has none yet)
    doneOpen: false,
    loaded: false,
  };
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s);
  const wide = () => window.matchMedia("(min-width: 840px)").matches;
  const fallback = () => C.defaultGroupId(S.groups);
  const groupById = (id) => S.groups.find((g) => g.id === id) || null;
  const listOf = (t) => groupById(C.groupOf(t, fallback()));
  const listName = (t) => (listOf(t) || {}).name || t.group_name || "";
  const hueVar = (t) => `var(--${C.hueOf((listOf(t) || {}).color || t.group_color)})`;

  const TEMPLATE = `
    <header class="top-bar">
      <div class="top-bar-title-group">
        <h1 class="top-bar-title">Reminders</h1>
        <span class="top-bar-subtitle tk-summary" id="tk-summary" aria-live="polite"></span>
      </div>
      <div class="top-bar-actions"></div>
    </header>
    <div class="tk-body">
      <div class="tk-main" id="tk-main">
        <div class="tk-col">
          <div class="hidden" id="tasks-today"></div>
          <form class="tk-add" id="tk-add" autocomplete="off">
            <i data-lucide="plus" aria-hidden="true"></i>
            <input type="text" class="tk-add-input" id="tk-add-input" placeholder="Add a reminder…" aria-label="Add a reminder" enterkeyhint="done" maxlength="300">
          </form>
          <div class="tk-lists" id="tk-lists" role="group" aria-label="Lists"></div>
          <div class="tk-sections" id="tk-sections"></div>
        </div>
      </div>
      <aside class="tk-pane" id="tk-pane" aria-labelledby="tk-ed-title" hidden></aside>
    </div>
    <div class="tk-scrim" id="tk-scrim" hidden></div>
    <div class="ibx-toast tk-toast hidden" id="tk-toast" role="status"></div>

    <div class="modal-overlay" id="tk-lists-modal" role="dialog" aria-modal="true" aria-labelledby="tk-lists-h">
      <div class="modal-sheet">
        <div class="modal-header">
          <h2 class="modal-title" id="tk-lists-h">Lists</h2>
          <button type="button" class="icon-btn" data-close-lists title="Close"><i data-lucide="x"></i></button>
        </div>
        <div class="modal-body">
          <div class="dn-group" id="tk-lists-rows"></div>
          <form class="tk-newlist" id="tk-newlist">
            <input type="text" class="dn-input" id="tk-newlist-name" placeholder="New list" aria-label="New list name" maxlength="60" required>
            <button type="submit" class="btn-tonal">Add list</button>
          </form>
        </div>
      </div>
    </div>`;

  // ---------- data ----------
  async function load() {
    const [t, g, z] = await Promise.all([A.json("GET", "/api/tasks"), A.json("GET", "/api/task-groups"), A.json("GET", "/api/zones")]);
    if (t.status === 200 && Array.isArray(t.body)) S.tasks = t.body;
    if (g.status === 200 && Array.isArray(g.body)) S.groups = g.body;
    if (z.status === 200 && Array.isArray(z.body)) S.zones = z.body;
    if (S.group !== null && !groupById(S.group)) S.group = null;
    const first = !S.loaded;
    S.loaded = true;
    if (S.selected && !S.tasks.some((x) => x.id === S.selected)) closeEditor(true);
    renderLists();
    renderList(first);
    if (S.selected && !S.dirty) { S.draft = C.editorState(task(S.selected), S.zones, fallback()); renderEditor(); }
  }
  /** The user has an add-on that follows their trains, so a reminder can wait for one. */
  const onTrains = () => (((A.me && A.me()) || {}).moments || []).includes("train");
  const task = (id) => S.tasks.find((x) => x.id === id) || null;
  const put = (id, body) => A.json("PUT", `/api/tasks/${encodeURIComponent(id)}`, body);
  const ok = (r) => r.status >= 200 && r.status < 300;
  const err = (r, fallbackText) => (r.body && (r.body.error || r.body.message)) || (r.status ? fallbackText : "No connection: nothing changed");

  // ---------- the snackbar ----------
  let toastTimer = null;
  let toastUndo = null;
  function toast(text, undo, isError) {
    const el = $("tk-toast");
    toastUndo = undo || null;
    // The sentence is the interface's (left to right); a quoted title inside it keeps its own direction.
    el.innerHTML = `<span class="tk-toast-text">${esc(text).replace(/‘([^’]*)’/g, "‘<bdi>$1</bdi>’")}</span>` + (undo ? `<button type="button" data-undo>Undo</button>` : "")
      + (isError ? `<button type="button" data-toast-close aria-label="Dismiss">OK</button>` : "");
    el.setAttribute("role", isError ? "alert" : "status");
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    if (!isError) toastTimer = setTimeout(() => el.classList.add("hidden"), undo ? 8000 : 4000);
  }
  const hideToast = () => { $("tk-toast").classList.add("hidden"); toastUndo = null; };

  // ---------- the lists filter ----------
  function renderLists() {
    const def = fallback();
    const count = (id) => S.tasks.filter((t) => !C.isDone(t) && (id === null || C.groupOf(t, def) === id)).length;
    const chip = (id, name, hue) => `<button type="button" class="chip tk-chip" data-list="${esc(id === null ? "" : id)}" aria-pressed="${S.group === id}">`
      + (hue ? `<span class="tk-dot" style="--hue: var(--${hue})" aria-hidden="true"></span>` : "")
      + `<span dir="auto">${esc(name)}</span><span class="n">${count(id)}</span></button>`;
    const ordered = [...S.groups.filter((g) => g.id === def), ...S.groups.filter((g) => g.id !== def)];
    $("tk-lists").innerHTML = chip(null, "All", "")
      + ordered.map((g) => chip(g.id, g.name, C.hueOf(g.color))).join("")
      + `<button type="button" class="btn-text tk-edit-lists" id="tk-edit-lists">Edit lists</button>`;
  }

  // ---------- the list ----------
  function rowHtml(t, moment, now) {
    const done = C.isDone(t);
    const late = moment === "late";
    const title = esc(t.title || "");
    const line = done ? C.doneLine(t, listName(t)) : C.rowLine(t, now, listName(t), moment);
    const high = !done && String(t.priority || "").toLowerCase() === "high";
    return `
      <div class="dn-item tk-row${late ? " late" : ""}${done ? " done" : ""}${t.id === S.selected ? " selected" : ""}" role="listitem" data-id="${esc(t.id)}" style="--hue: ${late ? "var(--warm)" : hueVar(t)}">
        <button type="button" class="tk-ring${done ? " on" : ""}" data-ring aria-pressed="${done}" aria-label="${done ? "Mark as not done" : "Mark as done"}: ${title}" title="${done ? "Not done" : "Done"}">
          <span class="tk-ring-c" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M6.5 12.5l3.5 3.5 7.5-8"/></svg></span>
        </button>
        <button type="button" class="tk-open dn-item-text" data-open aria-label="${title}, ${esc(line)}. Edit">
          <span class="dn-item-title tk-title" dir="auto">${title}</span>
          ${line ? `<span class="dn-item-sub tk-line" dir="auto">${esc(line)}</span>` : ""}
        </button>
        ${high ? `<span class="dn-item-trail tk-prio" title="High priority"><i data-lucide="flag" aria-hidden="true"></i><span class="nav-sr-only">High priority</span></span>` : ""}
      </div>`;
  }

  function renderList(first) {
    const now = new Date();
    const sections = C.momentSections(S.tasks, now, { group: S.group, fallback: fallback() });
    const done = C.doneTasks(S.tasks, { group: S.group, fallback: fallback() });
    A.motion.number($("tk-summary"), C.summary(sections));
    const box = $("tk-sections");
    if (!sections.length) {
      const name = S.group ? (groupById(S.group) || {}).name : "";
      box.innerHTML = `<p class="dn-empty tk-empty">${S.group ? `Nothing open in ${A.bdi(name)}.` : "Nothing open. Reminders you add here, or ask Dana for, show up by when they reach you."}</p>`;
    } else {
      box.innerHTML = sections.map((s) => `
        <section class="dn-section tk-section" data-moment="${esc(s.key)}" aria-labelledby="tk-h-${esc(s.key)}">
          <div class="dn-section-head">
            <h2 class="dn-section-title" id="tk-h-${esc(s.key)}">${esc(s.title)}</h2>
            ${s.meta ? `<span class="dn-section-meta${s.key === "late" ? " warm" : ""}">${esc(s.meta)}</span>` : ""}
          </div>
          <div class="dn-group${s.key === "late" ? " warm" : ""}" role="list">${s.tasks.map((t) => rowHtml(t, s.key, now)).join("")}</div>
        </section>`).join("");
    }
    if (done.length) {
      box.insertAdjacentHTML("beforeend", `
        <section class="dn-section tk-section tk-done">
          <button type="button" class="tk-fold" id="tk-done-toggle" aria-expanded="${S.doneOpen}" aria-controls="tk-done-rows">
            <i data-lucide="chevron-right" aria-hidden="true"></i><span>Done</span><span class="dn-section-meta">${done.length}</span>
          </button>
          <div class="dn-group" role="list" id="tk-done-rows"${S.doneOpen ? "" : " hidden"}>${done.slice(0, 50).map((t) => rowHtml(t, null, now)).join("")}</div>
        </section>`);
    }
    if (first) A.motion.arrive(box);
    A.icons();
  }

  // ---------- completing ----------
  async function setDone(id, done) {
    const t = task(id);
    if (!t) return;
    const row = $("tk-sections").querySelector(`.tk-row[data-id="${CSS.escape(id)}"]`);
    const ring = row && row.querySelector(".tk-ring");
    if (ring) { ring.classList.toggle("on", done); ring.setAttribute("aria-pressed", String(done)); }
    const request = put(id, { status: done ? "completed" : "needs_action" });
    if (row && done && !A.motion.reduced()) {
      row.classList.add("tk-completing");
      await new Promise((r) => setTimeout(r, 260));   // the ring fills and the check draws first
    }
    if (row) await A.motion.complete(row);
    const r = await request;
    if (!ok(r)) {
      toast(`Couldn't ${done ? "complete" : "reopen"} it: ${err(r, "the server refused")}`, null, true);
      await load();
      return;
    }
    t.status = done ? "completed" : "needs_action";
    renderLists();
    renderList();
    if (S.selected === id) renderEditor();
    const quoted = `‘${t.title}’`;
    if (done) toast(`Done: ${quoted}`, async () => { await put(id, { status: "needs_action" }); await load(); A.motion.flash(rowEl(id)); });
    else { toast(`Back to open: ${quoted}`); A.motion.flash(rowEl(id)); }
    load();
  }
  const rowEl = (id) => $("tk-sections").querySelector(`.tk-row[data-id="${CSS.escape(id)}"]`);

  // ---------- adding ----------
  async function add(title) {
    const input = $("tk-add-input");
    input.disabled = true;
    const body = { title };
    if (S.group) body.group_id = S.group;
    const r = await A.json("POST", "/api/tasks", body);
    input.disabled = false;
    input.focus();
    if (!ok(r)) { toast(`Couldn't add it: ${err(r, "the server refused")}`, null, true); return; }
    input.value = "";
    const id = r.body && r.body.id;
    await load();
    const el = id && rowEl(id);
    if (el && !A.motion.reduced()) { el.classList.add("dn-new"); el.addEventListener("animationend", () => el.classList.remove("dn-new"), { once: true }); }
    toast(`Added ‘${title}’`, id ? async () => { await A.json("DELETE", `/api/tasks/${encodeURIComponent(id)}`); if (S.selected === id) closeEditor(true); await load(); } : null);
  }

  // ---------- the editor ----------
  function openEditor(id) {
    const t = task(id);
    if (!t) return;
    S.selected = id;
    S.draft = C.editorState(t, S.zones, fallback());
    S.dirty = false;
    S.otherTime = Boolean(S.draft.time) && !C.quickTimes(new Date()).some((q) => q.value === S.draft.time);
    S.confirmDelete = false;
    S.dueOpen = false;
    $("tk-sections").querySelectorAll(".tk-row").forEach((r) => r.classList.toggle("selected", r.dataset.id === id));
    const pane = $("tk-pane");
    const opening = pane.hidden;
    pane.hidden = false;
    root.classList.add("tk-editing");
    $("tk-scrim").hidden = wide();
    renderEditor();
    if (opening && !A.motion.reduced()) { pane.classList.remove("tk-in"); void pane.offsetWidth; pane.classList.add("tk-in"); }
    pane.querySelector("[data-close-editor]")?.focus({ preventScroll: true });   // the keyboard moves into the editor; no on-screen keyboard pops up
  }

  function closeEditor(silent) {
    const was = S.selected;
    S.selected = null; S.draft = null; S.dirty = false; S.confirmDelete = false;
    const pane = $("tk-pane");
    if (pane) { pane.hidden = true; pane.innerHTML = ""; }
    $("tk-scrim").hidden = true;
    root.classList.remove("tk-editing");
    $("tk-sections").querySelectorAll(".tk-row.selected").forEach((r) => r.classList.remove("selected"));
    if (!silent && was) rowEl(was)?.querySelector("[data-open]")?.focus();
  }

  function renderEditor() {
    const pane = $("tk-pane");
    const t = task(S.selected);
    const d = S.draft;
    if (!t || !d || pane.hidden) return;
    const now = new Date();
    const done = C.isDone(t);
    const moment = C.momentOf(t, now);
    const late = moment === "late";
    const quick = C.quickTimes(now);
    const home = C.homeZone(S.zones);
    const choice = (attr, value, label, on) => `<button type="button" class="tk-choice" data-${attr}="${esc(value)}" aria-pressed="${on}">${esc(label)}</button>`;
    const timeKey = !d.time ? "none" : (quick.find((q) => q.value === d.time) || {}).key || "other";
    const sw = (key, label, sub, on, disabled) => `
      <label class="dn-item tk-switch${disabled ? " disabled" : ""}">
        <span class="dn-item-text"><span class="dn-item-title">${esc(label)}</span>${sub ? `<span class="dn-item-sub">${sub}</span>` : ""}</span>
        <input type="checkbox" role="switch" data-moment="${esc(key)}"${on ? " checked" : ""}${disabled ? " disabled" : ""}>
        <span class="tk-switch-track" aria-hidden="true"></span>
      </label>`;
    const placeText = d.place ? `${d.place.event === "leave" ? "Leaving" : "Arriving at"} ${A.esc(d.place.location.charAt(0).toUpperCase() + d.place.location.slice(1))}` : "";
    const def = fallback();
    const lists = [...S.groups.filter((g) => g.id === def), ...S.groups.filter((g) => g.id !== def)];
    const whenNow = C.timeWords(d.time, now);
    const sheetLine = C.rowLine(t, now, listName(t), null) || "No moment";
    const dueOpen = Boolean(d.due) || S.dueOpen;
    pane.innerHTML = `
      <div class="tk-ed" style="--hue: ${late && !done ? "var(--warm)" : `var(--${C.hueOf((groupById(d.group) || {}).color)})`}">
        <div class="tk-ed-grab" aria-hidden="true"></div>
        <div class="tk-ed-head">
          <button type="button" class="tk-ring${done ? " on" : ""}" data-ring-editor aria-pressed="${done}" aria-label="${done ? "Mark as not done" : "Mark as done"}" title="${done ? "Not done" : "Done"}">
            <span class="tk-ring-c" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M6.5 12.5l3.5 3.5 7.5-8"/></svg></span>
          </button>
          <div class="tk-ed-titlebox">
            <textarea class="tk-ed-title" id="tk-ed-title" rows="1" dir="auto" aria-label="Title" maxlength="300">${esc(d.title)}</textarea>
            <span class="tk-ed-sub${late && !done ? " late" : ""}" dir="auto">${esc(done ? C.doneLine(t, "Done") : sheetLine)}</span>
          </div>
          <button type="button" class="icon-btn" data-close-editor title="Close"><i data-lucide="x"></i></button>
        </div>
        <div class="tk-ed-body">
          <section class="tk-ed-sec" aria-labelledby="tk-ed-when">
            <h3 class="tk-ed-h" id="tk-ed-when">When</h3>
            <div class="tk-choices" role="group" aria-labelledby="tk-ed-when">
              ${choice("time", "none", "No time", timeKey === "none")}
              ${quick.map((q) => choice("time", q.key, q.label, timeKey === q.key)).join("")}
              ${choice("time", "other", timeKey === "other" && whenNow ? whenNow : "Other date and time", timeKey === "other" || S.otherTime)}
            </div>
            <input type="datetime-local" class="dn-input tk-ed-dt" id="tk-ed-dt" aria-label="Date and time" value="${esc(d.time)}"${S.otherTime || timeKey === "other" ? "" : " hidden"}>
            ${dueOpen ? `<div class="tk-due">
              <label class="tk-due-label" for="tk-ed-due">Due date</label>
              <input type="date" class="dn-input tk-ed-due" id="tk-ed-due" value="${esc(d.due)}">
              <button type="button" class="btn-text" data-clear-due>${d.due ? "Clear" : "Cancel"}</button>
            </div>` : `<button type="button" class="btn-text tk-due-add" data-add-due><i data-lucide="calendar" aria-hidden="true"></i>Add a due date</button>`}
          </section>
          <section class="tk-ed-sec" aria-labelledby="tk-ed-moments">
            <h3 class="tk-ed-h" id="tk-ed-moments">Moments</h3>
            <div class="dn-group">
              ${sw("wake", "On waking", "", d.wake, false)}
              ${sw("home", "Arriving home", home ? "" : "Add your Home in Settings → Zones", d.home, !home && !d.home)}
              ${d.place ? sw("place", placeText, "", true, false) : ""}
              ${sw("car", d.car === "leave" ? "Getting out of the car" : "In the car", "", Boolean(d.car), false)}
              ${onTrains() || d.train ? sw("train", "On the train", "", d.train === "enter", false) + sw("offtrain", "Getting off the train", "", d.train === "leave", false) : ""}
            </div>
          </section>
          <section class="tk-ed-sec">
            <label class="tk-ed-h" for="tk-ed-list">List</label>
            <select class="form-control tk-ed-list" id="tk-ed-list">${lists.map((g) => `<option value="${esc(g.id)}"${g.id === d.group ? " selected" : ""}>${esc(g.name)}</option>`).join("")}</select>
          </section>
          <section class="tk-ed-sec" aria-labelledby="tk-ed-prio">
            <h3 class="tk-ed-h" id="tk-ed-prio">Priority</h3>
            <div class="dn-seg tk-seg" role="group" aria-labelledby="tk-ed-prio">
              ${["low", "medium", "high"].map((p) => `<button type="button" class="dn-seg-btn" data-prio="${p}" aria-pressed="${d.priority === p}">${p.charAt(0).toUpperCase() + p.slice(1)}</button>`).join("")}
            </div>
          </section>
          <section class="tk-ed-sec">
            <label class="tk-ed-h" for="tk-ed-notes">Notes</label>
            <textarea class="dn-input tk-ed-notes" id="tk-ed-notes" rows="3" dir="auto" placeholder="Anything to remember with it">${esc(d.notes)}</textarea>
          </section>
        </div>
        <div class="tk-ed-foot">
          ${S.confirmDelete
            ? `<span class="tk-confirm" dir="auto">Delete ${A.bdi(`‘${t.title}’`)}?</span>
               <button type="button" class="btn-text" data-delete-no>Keep it</button>
               <button type="button" class="btn-primary danger" data-delete-yes>Delete</button>`
            : `<button type="button" class="btn-ghost-danger" data-delete>Delete</button>
               <span class="tk-foot-gap"></span>
               <button type="button" class="btn-primary" data-save${S.dirty ? "" : " disabled"}>Save</button>`}
        </div>
      </div>`;
    fitTitle();
    A.icons();
  }

  function fitTitle() {
    const ta = $("tk-ed-title");
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${ta.scrollHeight}px`;
  }

  function markDirty() {
    S.dirty = true;
    const b = $("tk-pane").querySelector("[data-save]");
    if (b) b.disabled = !S.draft.title.trim();
  }

  async function saveEditor() {
    const t = task(S.selected);
    if (!t || !S.draft || !S.draft.title.trim()) return;
    const d = { ...S.draft, homeName: C.homeZone(S.zones) || "home" };
    const btn = $("tk-pane").querySelector("[data-save]");
    if (btn) btn.disabled = true;
    const r = await put(t.id, C.saveBody(t, d));
    if (!ok(r)) {
      if (btn) btn.disabled = false;
      toast(`Couldn't save it: ${err(r, "the server refused")}`, null, true);
      return;
    }
    S.dirty = false;
    toast(`Saved ‘${S.draft.title.trim()}’`);
    const id = t.id;
    if (!wide()) closeEditor(true);
    await load();
    A.motion.flash(rowEl(id));
  }

  async function deleteSelected() {
    const t = task(S.selected);
    if (!t) return;
    const r = await A.json("DELETE", `/api/tasks/${encodeURIComponent(t.id)}`);
    if (!ok(r)) { toast(`Couldn't delete it: ${err(r, "the server refused")}`, null, true); return; }
    closeEditor(true);
    toast(`Deleted ‘${t.title}’`);
    load();
  }

  // ---------- lists ----------
  function renderListRows() {
    const def = fallback();
    $("tk-lists-rows").innerHTML = S.groups.map((g) => `
      <div class="dn-item">
        <span class="tk-dot big" style="--hue: var(--${C.hueOf(g.color)})" aria-hidden="true"></span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(g.name)}</span>
          <span class="dn-item-sub">${g.id === def ? "Reminders without a list go here" : `${S.tasks.filter((t) => !C.isDone(t) && C.groupOf(t, def) === g.id).length} open`}</span></span>
        ${g.id === def ? "" : `<button type="button" class="btn-ghost-danger" data-delete-list="${esc(g.id)}">Delete</button>`}
      </div>`).join("");
  }

  async function addList(ev) {
    ev.preventDefault();
    const input = $("tk-newlist-name");
    const name = input.value.trim();
    if (!name) return;
    const palette = ["#F2A93B", "#5FBF8A", "#3DBFB3", "#5AA7F0", "#B892F2", "#F0709A"];   // the hues' stored values
    const r = await A.json("POST", "/api/task-groups", { name, emoji: "", color: palette[S.groups.length % palette.length], description: "" });
    if (!ok(r)) { toast(`Couldn't add the list: ${err(r, "the server refused")}`, null, true); return; }
    input.value = "";
    await load();
    renderListRows();
  }

  // ---------- wiring (once, on the first mount) ----------
  function wire() {
    root.addEventListener("click", async (ev) => {
      const t = ev.target;
      if (t.closest("[data-undo]")) { const fn = toastUndo; hideToast(); if (fn) await fn(); return; }
      if (t.closest("[data-toast-close]")) { hideToast(); return; }
      const chip = t.closest("[data-list]");
      if (chip) { S.group = chip.dataset.list || null; renderLists(); renderList(); return; }
      if (t.closest("#tk-edit-lists")) { renderListRows(); $("tk-lists-modal").classList.add("open"); A.icons(); return; }
      if (t.closest("[data-close-lists]") || t.id === "tk-lists-modal") { $("tk-lists-modal").classList.remove("open"); return; }
      const delList = t.closest("[data-delete-list]");
      if (delList) {
        const g = groupById(delList.dataset.deleteList);
        if (delList.dataset.armed !== "1") { delList.dataset.armed = "1"; delList.textContent = "Delete it"; delList.title = `Its reminders move to ${(groupById(fallback()) || {}).name || "General"}`; return; }
        const r = await A.json("DELETE", `/api/task-groups/${encodeURIComponent(delList.dataset.deleteList)}`);
        if (!ok(r)) toast(`Couldn't delete the list: ${err(r, "the server refused")}`, null, true);
        else toast(`Deleted the list ‘${g ? g.name : ""}’`);
        await load();
        renderListRows();
        return;
      }
      if (t.closest("#tk-done-toggle")) {
        S.doneOpen = !S.doneOpen;
        $("tk-done-toggle").setAttribute("aria-expanded", String(S.doneOpen));
        $("tk-done-rows").hidden = !S.doneOpen;
        return;
      }
      const ring = t.closest("[data-ring]");
      if (ring) { const row = ring.closest(".tk-row"); setDone(row.dataset.id, !ring.classList.contains("on")); return; }
      if (t.closest("[data-ring-editor]")) { const x = task(S.selected); if (x) setDone(x.id, !C.isDone(x)); return; }
      const open = t.closest(".tk-row");
      if (open && !t.closest("button:not([data-open])")) { openEditor(open.dataset.id); return; }
      if (t.closest("[data-close-editor]") || t.id === "tk-scrim") { closeEditor(); return; }
      const time = t.closest("[data-time]");
      if (time && S.draft) {
        const k = time.dataset.time;
        if (k === "none") { S.draft.time = ""; S.otherTime = false; }
        else if (k === "other") { S.otherTime = true; }
        else { S.draft.time = (C.quickTimes(new Date()).find((q) => q.key === k) || {}).value || ""; S.otherTime = false; }
        markDirty(); renderEditor();
        if (k === "other") { const dt = $("tk-ed-dt"); dt?.focus(); try { dt?.showPicker?.(); } catch (_) { /* not allowed */ } }
        return;
      }
      if (t.closest("[data-clear-due]") && S.draft) { if (S.draft.due) markDirty(); S.draft.due = ""; S.dueOpen = false; renderEditor(); return; }
      if (t.closest("[data-add-due]") && S.draft) { S.dueOpen = true; renderEditor(); $("tk-ed-due")?.focus(); return; }
      const prio = t.closest("[data-prio]");
      if (prio && S.draft) {
        S.draft.priority = prio.dataset.prio;
        prio.parentElement.querySelectorAll("[data-prio]").forEach((b) => b.setAttribute("aria-pressed", String(b === prio)));
        markDirty();
        return;
      }
      if (t.closest("[data-save]")) { saveEditor(); return; }
      if (t.closest("[data-delete]")) { S.confirmDelete = true; renderEditor(); $("tk-pane").querySelector("[data-delete-no]")?.focus(); return; }
      if (t.closest("[data-delete-no]")) { S.confirmDelete = false; renderEditor(); return; }
      if (t.closest("[data-delete-yes]")) { deleteSelected(); return; }
    });
    root.addEventListener("input", (ev) => {
      const t = ev.target;
      if (!S.draft) return;
      if (t.id === "tk-ed-title") { S.draft.title = t.value; fitTitle(); markDirty(); }
      else if (t.id === "tk-ed-notes") { S.draft.notes = t.value; markDirty(); }
    });
    root.addEventListener("change", (ev) => {
      const t = ev.target;
      if (!S.draft) return;
      if (t.id === "tk-ed-dt") { S.draft.time = t.value || ""; markDirty(); renderEditor(); }
      else if (t.id === "tk-ed-due") { S.draft.due = t.value || ""; markDirty(); renderEditor(); }
      else if (t.id === "tk-ed-list") { S.draft.group = t.value; markDirty(); renderEditor(); }
      else if (t.dataset.moment) {
        const k = t.dataset.moment;
        if (k === "wake") S.draft.wake = t.checked;
        if (k === "home") { S.draft.home = t.checked; if (t.checked) S.draft.place = null; }
        if (k === "place" && !t.checked) S.draft.place = null;
        if (k === "car") S.draft.car = t.checked ? (S.draft.car || "enter") : null;
        if (k === "train") S.draft.train = t.checked ? "enter" : null;
        if (k === "offtrain") S.draft.train = t.checked ? "leave" : null;
        markDirty(); renderEditor();
      }
    });
    root.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        if ($("tk-lists-modal").classList.contains("open")) { $("tk-lists-modal").classList.remove("open"); return; }
        if (S.selected) { ev.preventDefault(); closeEditor(); }
      }
      if (ev.key === "Enter" && ev.target.id === "tk-ed-title") { ev.preventDefault(); if (S.dirty) saveEditor(); }
      if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey) && S.draft && S.dirty) { ev.preventDefault(); saveEditor(); }
    });
    $("tk-add").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const title = $("tk-add-input").value.trim();
      if (title) add(title);
    });
    $("tk-newlist").addEventListener("submit", addList);
    window.matchMedia("(min-width: 840px)").addEventListener("change", () => { if (S.selected) $("tk-scrim").hidden = wide(); });
  }

  Dana.panel({
    scripts: ["tasks-core.js"],
    opens: ["task"],
    start(api) { A = api; C = window.DanaTasksCore; },
    async mount(el, api, arg) {
      if (!root) { root = el; el.classList.add("tk-page"); el.innerHTML = TEMPLATE; wire(); }
      A.piece("today", $("tasks-today"));
      await load();
      if (arg && task(String(arg))) { openEditor(String(arg)); rowEl(String(arg))?.scrollIntoView({ block: "center" }); }
    },
  });
})();
