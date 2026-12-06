/* Projects — the Projects place (docs/knowledge.md, "The web panel"), the knowledge addon's page. The pure part
 * is projects-core.js (loaded first, Dana.panel `scripts`).
 *
 *   GET    /api/projects                         the list (with date, budget, decisions made, committed)
 *   GET    /api/projects/{id}/keeper             from calls and payments (calls, people, amounts, paid, proposals)
 *   POST   /api/projects/{id}/compile            read the project's calls again → proposals
 *   POST   /api/suggestions/{id}/accept|dismiss  apply / dismiss a proposal (entry_update)
 *   GET    /api/projects/{id}/items              {project, sections, entries (+ files), tasks}
 *   POST   /api/projects · PUT|DELETE /api/projects/{id}        (change / delete: the owner)
 *   POST   /api/projects/{id}/sections · PUT|DELETE /api/sections/{id}
 *   POST   /api/entries · PUT|DELETE /api/entries/{id}
 *   POST   /api/entries/{id}/files (multipart) · DELETE /api/entries/{id}/files/{file_id}
 *
 * List-detail (docs/design.md): the projects as joined rows beside the open project (one at a time below
 * 840 px of panel, the project under a page header with its back button). A project is one page: its date and
 * budget in words, then each section as a section of the page — a decision's options compared in a table
 * (an option per row, its name fixed while the values scroll sideways), notes as rows — other items and
 * tasks. An item opens in a pane beside the page (840 px and wider) or a sheet. The chrome is the
 * interface's language and direction whatever the project's titles are; only content takes dir="auto".
 * Registered with Dana.panel (static/dana.js).
 */
(() => {
  "use strict";
  let C = null;          // DanaProjectsCore (projects-core.js), once loaded
  let A = null;          // the page's api (Dana.panel)
  let esc = null;
  const $ = (id) => document.getElementById(id);
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const store = {
    get(k, d) { try { return localStorage.getItem(k) ?? d; } catch (_) { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* ignore */ } },
  };
  const md = (text) => {
    const src = String(text || "");
    if (window.marked && window.DOMPurify) return DOMPurify.sanitize(marked.parse(src));
    return `<p>${esc(src).replace(/\n/g, "<br>")}</p>`;
  };
  const bdi = (s) => `<bdi>${esc(s)}</bdi>`;

  const S = {
    visible: false,
    list: null,            // GET /api/projects
    listError: "",
    projectId: store.get("dana_project", "") || null,
    data: null,            // GET /api/projects/{id}/items
    keeper: null,
    keeperAll: false,
    showArchived: false,
    entryId: null,         // the item open in the pane / sheet
    edit: null,            // in the item: "title" | "body" | "col:<key>" | "extra:<i>"
    dialog: null,          // {type: "project", draft} | {type: "section", draft}
    summaryEdit: null,     // {sectionId, text} while a section's summary is edited
    summaryOpen: new Set(),
    busy: false,
  };
  let loadSeq = 0;

  async function api(method, url, body) {
    let r;
    try {
      const isForm = body instanceof FormData;
      r = await fetch(url, { method, cache: "no-store",
                             headers: body !== undefined && !isForm ? { "Content-Type": "application/json" } : {},
                             body: body === undefined ? undefined : (isForm ? body : JSON.stringify(body)) });
    } catch (_) {
      return { status: 0, body: null };
    }
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    return { status: r.status, body: data };
  }

  const toast = (text) => A?.toast(text);
  const failed = (r, what) => toast(r.body?.message || r.body?.error || `Couldn't ${what}${r.status ? "" : ": no answer from Dana"}`);

  // ── Derived ───────────────────────────────────────────────────────────────────────
  const project = () => S.data?.project || null;
  const sections = () => S.data?.sections || [];
  const entries = () => S.data?.entries || [];
  const section = (id) => sections().find((s) => s.id === id) || null;
  const entry = (id) => entries().find((e) => e.id === id) || null;
  const canEdit = () => !!project() && project().access !== "read";
  const isOwner = () => !!project() && !project().access;
  const panel = () => $("panel-projects");
  // Wide = the list (or the item pane) beside the project: 840 px of the panel, not of the window (the chat pane
  // takes its share). Three = the list, the project and the item pane at once.
  const wide = () => (panel()?.clientWidth || window.innerWidth) >= 840;
  const three = () => (panel()?.clientWidth || window.innerWidth) >= 1240;

  // ── Loading ───────────────────────────────────────────────────────────────────────
  async function loadList() {
    const first = S.list === null;
    const r = await api("GET", "/api/projects");
    if (r.status === 200 && Array.isArray(r.body)) { S.list = r.body; S.listError = ""; }
    else S.listError = r.status === 403 ? "Projects aren't turned on for you." : "Couldn't load your projects.";
    if (S.projectId && S.list && !S.list.some((p) => p.id === S.projectId)) { S.projectId = null; S.data = null; }
    // On a wide screen the first visit opens a project right away (the list stays beside it).
    if (first && !S.projectId && S.list?.length && wide()) S.projectId = C.orderProjects(S.list)[0].id;
  }

  async function loadProject() {
    if (!S.projectId) { S.data = null; return; }
    const seq = ++loadSeq;
    const r = await api("GET", `/api/projects/${encodeURIComponent(S.projectId)}/items`);
    if (seq !== loadSeq) return;
    if (r.status === 200 && r.body) {
      S.data = r.body;
      C.setCurrency(S.data.project?.currency);
      if (S.entryId && !entry(S.entryId)) S.entryId = null;
      loadKeeper(S.projectId, seq);
    } else { S.data = null; S.projectId = null; }
  }

  // What the project gathered from calls and payments (GET /api/projects/{id}/keeper), drawn when it arrives.
  async function loadKeeper(id, seq) {
    const r = await api("GET", `/api/projects/${encodeURIComponent(id)}/keeper`);
    if (seq !== loadSeq || S.projectId !== id) return;
    S.keeper = r.status === 200 ? r.body : null;
    renderPage();
    icons();
  }

  async function refresh({ list = true } = {}) {
    if (list) await loadList();
    await loadProject();
    render();
  }

  async function openProject(id) {
    if (id === S.projectId && S.data) { if (!wide()) render(); return; }
    S.projectId = id; S.entryId = null; S.edit = null; S.summaryEdit = null; S.summaryOpen = new Set();
    S.keeper = null; S.keeperAll = false;
    store.set("dana_project", id || "");
    S.data = null;
    render();
    await loadProject();
    render();
    $("prj-page")?.scrollTo?.(0, 0);
  }

  function closeProject() {
    S.projectId = null; S.data = null; S.entryId = null; S.edit = null;
    store.set("dana_project", "");
    render();
  }

  // ── Render: frame ─────────────────────────────────────────────────────────────────
  function render() {
    const p = panel();
    if (!p) return;
    p.dataset.level = S.projectId ? "project" : "home";
    p.dataset.wide = wide() ? "1" : "0";
    p.dataset.three = three() ? "1" : "0";
    p.dataset.entry = S.entryId && entry(S.entryId) ? "open" : "";
    renderTop();
    renderList();
    renderPage();
    renderPane();
    renderDialog();
    icons();
  }

  // The header: the place header "Projects" (New project), or on a narrow screen with a project open the page
  // header (back, the project's title as content, its menu). Redrawn only when it changes (the shell keeps its
  // Ask Dana button in it).
  function renderTop() {
    const top = $("prj-top");
    if (!top) return;
    const p = project();
    let html;
    if (S.projectId && !wide()) {
      html = `<button class="icon-btn dn-back" data-act="back" aria-label="Back to projects" title="Back to projects"><i data-lucide="arrow-left"></i></button>
        <h1 class="top-bar-title" dir="auto">${esc(p?.title || "")}</h1>
        <div class="top-bar-actions">${p && canEdit() ? `<button class="dn-overflow" data-act="project-menu" aria-label="Project actions" title="Project actions" aria-haspopup="menu"><i data-lucide="more-horizontal"></i></button>` : ""}</div>`;
    } else {
      const all = S.list || [];
      const active = all.filter((x) => x.status !== "archived").length;
      const archived = all.length - active;
      const line = !S.list ? "" : !all.length ? "Decisions, notes and files, one project at a time"
        : [C.plural(active, "project"), archived ? `${archived} archived` : ""].filter(Boolean).join(" · ");
      html = `<div class="ibx-titles"><h1 class="top-bar-title">Projects</h1><span class="ibx-kicker">${esc(line)}</span></div>
        <div class="top-bar-actions"><button class="btn-tonal" data-act="new-project"><i data-lucide="plus"></i><span>New project</span></button></div>`;
    }
    const page = S.projectId && !wide();
    if (top.dataset.sig === html) return;
    top.dataset.sig = html;
    top.classList.toggle("page-header", page);
    top.innerHTML = html;
  }

  function renderList() {
    const el = $("prj-list");
    if (!el) return;
    if (S.listError) { el.innerHTML = `<div class="dn-empty">${esc(S.listError)}</div>`; return; }
    if (!S.list) { el.innerHTML = `<div class="dn-group prj-skel">${'<div class="dn-item dn-shimmer"></div>'.repeat(3)}</div>`; return; }
    if (!S.list.length) {
      el.innerHTML = `<div class="dn-empty">A wedding, a trip, a move: keep its decisions, notes and the files people send in one project.</div>`;
      return;
    }
    const all = C.orderProjects(S.list);
    const shown = all.filter((p) => S.showArchived || p.status !== "archived");
    const archived = all.filter((p) => p.status === "archived").length;
    const showSelected = wide();
    const rows = shown.map((p) => {
      const sel = showSelected && p.id === S.projectId;
      const sub = [C.projectLine(p), p.status === "archived" ? "Archived" : ""].filter(Boolean).map(esc).join(" · ")
        + (p.shared_by ? ` · Shared by ${bdi(p.shared_by)}` : "");
      const icon = p.status === "archived" ? "archive" : p.shared_by ? "folder-symlink" : "folder";
      return `<button class="dn-item prj-row ${sel ? "selected" : ""} ${p.status === "archived" ? "archived" : ""}" data-act="open-project" data-id="${esc(p.id)}" ${sel ? 'aria-current="true"' : ""}>
        <span class="dn-item-lead"><i data-lucide="${icon}"></i></span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(p.title)}</span><span class="dn-item-sub">${sub}</span></span>
        ${showSelected ? "" : `<span class="dn-item-trail"><i data-lucide="chevron-right"></i></span>`}
      </button>`;
    }).join("");
    el.innerHTML = `<div class="dn-group">${rows}</div>
      ${archived ? `<button class="btn-text prj-archived-toggle" data-act="toggle-archived">${S.showArchived ? "Hide archived" : `Show archived (${archived})`}</button>` : ""}`;
  }

  function renderPage() {
    const el = $("prj-page");
    if (!el) return;
    if (!S.projectId) {
      el.innerHTML = S.list?.length ? `<div class="dn-empty center">Pick a project.</div>` : "";
      return;
    }
    if (!S.data) {
      el.innerHTML = `<div class="prj-page-inner"><div class="prj-skel-title dn-shimmer"></div><div class="dn-group prj-skel">${'<div class="dn-item dn-shimmer"></div>'.repeat(4)}</div></div>`;
      return;
    }
    el.innerHTML = projectHtml();
  }

  // ── Render: the project page ──────────────────────────────────────────────────────
  function projectHtml() {
    const p = project();
    const secs = sections();
    const loose = entries().filter((e) => !e.section_id);
    const tasks = S.data.tasks || [];
    const cd = C.countdown(p.target_date);
    const budget = C.budgetInfo(p, secs, entries());
    const meta = [
      cd ? `${esc(C.longDate(p.target_date))} · ${esc(cd.label)}` : "",
      budget ? esc(C.budgetLine(budget)) : "",
      p.shared_by ? `Shared by ${bdi(p.shared_by)}${p.access === "read" ? " · view only" : ""}` : "",
      p.status === "archived" ? "Archived" : "",
    ].filter(Boolean).join(" · ");
    const over = budget?.budget && budget.left < 0;
    const head = `
      <header class="prj-head">
        <div class="prj-head-row">
          <h2 class="prj-title" dir="auto">${esc(p.title)}</h2>
          ${canEdit() ? `<button class="dn-overflow" data-act="project-menu" aria-label="Project actions" title="Project actions" aria-haspopup="menu"><i data-lucide="more-horizontal"></i></button>` : ""}
        </div>
        ${meta ? `<p class="prj-meta">${meta}</p>` : ""}
        ${budget?.budget ? `<div class="prj-bar ${over ? "over" : ""}" role="progressbar" aria-label="Budget used" aria-valuenow="${budget.pct}" aria-valuemin="0" aria-valuemax="100"><span style="width:${budget.pct}%"></span></div>` : ""}
        ${p.description ? `<p class="prj-desc" dir="auto">${esc(p.description)}</p>` : ""}
      </header>`;
    const body = secs.map(sectionHtml).join("");
    const looseHtml = loose.length ? `<section class="dn-section">
        <div class="dn-section-head"><h3 class="dn-section-title">Other items</h3><span class="dn-section-meta">${loose.length}</span></div>
        <div class="dn-group">${loose.map(itemRow).join("")}</div></section>` : "";
    const tasksHtml = tasks.length ? `<section class="dn-section">
        <div class="dn-section-head"><h3 class="dn-section-title">Reminders</h3><span class="dn-section-meta">${tasks.filter((x) => x.status !== "done").length} open</span></div>
        <div class="dn-group">${tasks.map((x) => `<div class="dn-item prj-task ${x.status === "done" ? "done" : ""}">
          <span class="prj-task-check"><i data-lucide="${x.status === "done" ? "circle-check" : "circle"}"></i></span>
          <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(x.title)}</span></span></div>`).join("")}</div></section>` : "";
    const empty = !secs.length && !loose.length ? `<div class="dn-empty">Add a section for a decision to compare options side by side, or for notes. Dana can fill them in from a chat too.</div>` : "";
    const add = canEdit() ? `<div class="prj-add-section"><button class="btn-text" data-act="new-section"><i data-lucide="plus"></i><span>Add section</span></button></div>` : "";
    return `<div class="prj-page-inner">${head}${keeperHtml()}${empty}${body}${looseHtml}${tasksHtml}${add}</div>`;
  }

  // From calls and payments: proposals (Apply; Dismiss in the menu), paid vs budget, the calls, who, amounts quoted.
  function keeperHtml() {
    const k = S.keeper;
    if (!k || (!k.calls.length && !k.payments.length && !k.proposals.length)) return "";
    const b = k.budget || {};
    const paid = k.payments.length ? [`Paid ${C.money(b.paid)}`, b.remaining != null ? `${C.money(b.remaining)} remaining` : "",
      b.left_to_pay ? `${C.money(b.left_to_pay)} left to pay on what's chosen` : ""].filter(Boolean).join(" · ") : "";
    const props = k.proposals.map((x) => `<div class="dn-item prj-prop" data-sug="${esc(x.id)}">
        <span class="dn-item-lead"><i data-lucide="${x.change === "new_option" ? "circle-plus" : "pencil-line"}"></i></span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(x.title)}</span>${x.evidence ? `<span class="dn-item-sub" dir="auto">${esc(C.preview(x.evidence, 110))}</span>` : ""}</span>
        ${canEdit() ? `<span class="dn-item-trail"><button class="dn-pill small" data-act="keep-apply" data-id="${esc(x.id)}">Apply</button>
        <button class="dn-overflow" data-act="keep-more" data-id="${esc(x.id)}" aria-label="More" title="More"><i data-lucide="more-horizontal"></i></button></span>` : ""}
      </div>`).join("");
    const calls = k.calls.slice(0, S.keeperAll ? 200 : 5).map((c) => `<div class="dn-item">
        <span class="dn-item-lead round"><i data-lucide="phone"></i></span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(c.title)}</span>
          <span class="dn-item-sub">${[c.contact ? bdi(c.contact) : "", esc(C.longDate(c.at)), ...c.amounts.map(bdi)].filter(Boolean).join(" · ")}</span></span>
      </div>`).join("");
    const more = k.calls.length > 5 && !S.keeperAll ? `<button class="btn-text" data-act="keep-all">All ${k.calls.length} calls</button>` : "";
    const people = k.people.length ? `<p class="dn-support prj-keep-people">With ${k.people.slice(0, 12).map((x) => `${bdi(x.name)} (${x.calls})`).join(", ")}</p>` : "";
    return `<section class="dn-section">
        <div class="dn-section-head prj-sec-head"><h3 class="dn-section-title">From calls</h3><span class="dn-section-meta">${C.plural(k.calls.length, "call")}</span>
          ${canEdit() && k.calls.length ? `<button class="dn-overflow" data-act="keep-menu" aria-label="From calls actions" title="More"><i data-lucide="more-horizontal"></i></button>` : ""}</div>
        ${paid ? `<p class="dn-support prj-keep-paid">${esc(paid)}</p>` : ""}
        ${props || calls ? `<div class="dn-group">${props}${calls}</div>` : ""}
        ${people}${more}
      </section>`;
  }

  function sectionHtml(s) {
    const mine = C.orderOptions(entries().filter((e) => e.section_id === s.id));
    const isOptions = s.kind === "options";
    const st = C.sectionState(s, entries());
    // The meta in the interface's words; a chosen option's name is content (isolated).
    const meta = isOptions && st.chosen.length ? `Chosen: ${st.chosen.map((e) => bdi(e.title)).join(", ")}`
      : esc(isOptions ? st.line.replace(/ · not decided$/, mine.length ? " · not decided" : "") : mine.length ? C.plural(mine.length, "item") : "");
    const parts = [];
    const summary = summaryHtml(s);
    if (summary) parts.push(summary);
    if (isOptions && mine.length) parts.push(compareHtml(s, mine));
    if (!isOptions) parts.push(...mine.map(itemRow));
    if (canEdit()) {
      parts.push(`<form class="prj-add" data-form="add-entry" data-section="${esc(s.id)}">
        <i data-lucide="plus" aria-hidden="true"></i>
        <input name="title" class="prj-add-input" placeholder="${isOptions ? "Add an option…" : "Add a note…"}" autocomplete="off" dir="auto" maxlength="120" aria-label="${isOptions ? "New option" : "New note"} in ${esc(s.title)}">
        <button class="btn-text prj-add-btn" type="submit">Add</button>
      </form>`);
    } else if (!mine.length) parts.push(`<div class="prj-none-row">${isOptions ? "No options yet." : "Nothing here yet."}</div>`);
    return `<section class="dn-section prj-sec" data-section-id="${esc(s.id)}">
      <div class="dn-section-head prj-sec-head">
        <h3 class="dn-section-title" dir="auto">${esc(s.title)}</h3>
        ${meta ? `<span class="dn-section-meta ${st.decided ? "prj-decided" : ""}">${meta}</span>` : ""}
        ${canEdit() ? `<button class="dn-overflow" data-act="section-menu" data-id="${esc(s.id)}" aria-label="${esc(s.title)}: actions" title="Section actions" aria-haspopup="menu"><i data-lucide="more-horizontal"></i></button>` : ""}
      </div>
      <div class="dn-group prj-sec-group">${parts.join("")}</div>
    </section>`;
  }

  function summaryHtml(s) {
    if (S.summaryEdit?.sectionId === s.id) {
      return `<div class="prj-summary editing">
        <textarea class="dn-input prj-textarea" id="prj-summary-text" rows="8" dir="auto" placeholder="The short version, the comparison, the recommendation… (Markdown)" aria-label="Summary of ${esc(s.title)}">${esc(S.summaryEdit.text)}</textarea>
        <div class="ibx-btns prj-row-end"><button class="btn-text" data-act="summary-cancel">Cancel</button><button class="btn-primary" data-act="summary-save" data-id="${esc(s.id)}">Save</button></div>
      </div>`;
    }
    if (!s.summary) return "";
    const long = s.summary.length > 600;
    const open = S.summaryOpen.has(s.id);
    return `<div class="prj-summary ${long && !open ? "clamped" : ""}">
      <span class="prj-summary-icon" aria-hidden="true"><i data-lucide="sparkles"></i></span>
      <div class="prj-summary-text">
        <div class="markdown-body prj-md" dir="auto">${md(s.summary)}</div>
        ${long ? `<button class="btn-text prj-more" data-act="summary-toggle" data-id="${esc(s.id)}">${open ? "Show less" : "Show all"}</button>` : ""}
      </div>
    </div>`;
  }

  // A decision's options compared: one option per row (its name and decision fixed at the start while the
  // values scroll sideways), a column per compared value, then notes and files. The best value of a column
  // is marked in words ("Lowest", "Best"); rejected options are faded.
  function compareHtml(s, mine) {
    const best = C.bestIds(s, mine);
    const cols = s.columns || [];
    const anyFiles = mine.some((e) => e.files?.length);
    const head = `<tr><th scope="col" class="prj-cmp-name">Option</th>${cols.map((col) => `<th scope="col" dir="auto">${esc(col.name)}</th>`).join("")}<th scope="col">Notes</th>${anyFiles ? `<th scope="col" class="prj-cmp-files">Files</th>` : ""}</tr>`;
    const rows = mine.map((e) => {
      const d = e.decision || "";
      const word = C.decisionWord(d);
      const cells = cols.map((col) => {
        const isBest = best[col.key]?.has(e.id);
        return `<td class="${isBest ? "best" : ""} prj-t-${esc(col.type || "text")}">${C.valueHtml(col, C.valueOf(e, col))}${isBest ? `<span class="prj-best">${C.bestWay(col) === "low" ? "Lowest" : "Best"}</span>` : ""}</td>`;
      }).join("");
      const note = C.preview(e.body, 80);
      return `<tr class="prj-opt ${d || "option"} ${e.id === S.entryId ? "open" : ""}" data-act="open-entry" data-id="${esc(e.id)}">
        <th scope="row" class="prj-cmp-name"><button class="prj-opt-btn" data-act="open-entry" data-id="${esc(e.id)}">
          ${d === "chosen" ? `<i data-lucide="circle-check" class="prj-opt-icon" aria-hidden="true"></i>` : ""}
          <span class="prj-opt-text"><span class="prj-opt-title" dir="auto">${esc(e.title)}</span>${word ? `<span class="prj-opt-state">${word}</span>` : ""}</span></button></th>
        ${cells}
        <td class="prj-cmp-note">${note ? `<span dir="auto">${esc(note)}</span>` : `<span class="prj-none">—</span>`}</td>
        ${anyFiles ? `<td class="prj-cmp-files">${e.files?.length ? `<span class="prj-files-n"><i data-lucide="paperclip" aria-hidden="true"></i>${e.files.length}</span>` : `<span class="prj-none">—</span>`}</td>` : ""}
      </tr>`;
    }).join("");
    return `<div class="prj-cmp-wrap" tabindex="0" role="region" aria-label="${esc(s.title)}: options compared"><table class="prj-cmp"><thead>${head}</thead><tbody>${rows}</tbody></table></div>`;
  }

  function itemRow(e) {
    const files = e.files?.length || 0;
    const sub = e.url ? C.host(e.url) : C.preview(e.summary || e.body, 90);
    return `<button class="dn-item prj-item ${e.id === S.entryId ? "selected" : ""}" data-act="open-entry" data-id="${esc(e.id)}">
      <span class="dn-item-lead"><i data-lucide="${e.url ? "link" : e.kind === "record" ? "id-card" : "sticky-note"}"></i></span>
      <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(e.title || "Untitled")}</span>${sub ? `<span class="dn-item-sub" dir="auto">${esc(sub)}</span>` : ""}</span>
      ${files ? `<span class="dn-item-trail" title="${C.plural(files, "file")}"><i data-lucide="paperclip"></i>${files}</span>` : ""}
    </button>`;
  }

  // ── Render: the item (a pane beside the page, or a sheet) ─────────────────────────
  function renderPane() {
    const pane = $("prj-pane");
    const scrim = $("prj-scrim");
    if (!pane) return;
    const e = S.entryId ? entry(S.entryId) : null;
    pane.classList.toggle("hidden", !e);
    scrim.classList.toggle("hidden", !e || wide());
    pane.setAttribute("role", e && !wide() ? "dialog" : "complementary");
    if (e && !wide()) pane.setAttribute("aria-modal", "true"); else pane.removeAttribute("aria-modal");
    pane.innerHTML = e ? entryHtml(e) : "";
  }

  function entryHtml(e) {
    const s = section(e.section_id) || null;
    const isOption = s?.kind === "options";
    const edit = canEdit();
    const phone = C.firstPhone(e, s);
    const link = C.safeUrl(e.url);
    const extras = C.extraFields(e, s);
    const editing = S.edit;
    const valueRow = (col, v, editKey) => {
      const label = `<span class="prj-kv-label" dir="auto">${esc(col.name)}</span>`;
      if (editing === editKey) return `<div class="dn-item prj-kv editing">${label}${valueInput(col, v)}</div>`;
      return edit
        ? `<div class="dn-item prj-kv editable" data-act="edit-value" data-key="${esc(editKey)}" tabindex="0" role="button" aria-label="Change ${esc(col.name)}">${label}<span class="prj-kv-value">${C.valueHtml(col, v)}</span></div>`
        : `<div class="dn-item prj-kv">${label}<span class="prj-kv-value">${C.valueHtml(col, v)}</span></div>`;
    };
    const values = (s?.columns || []).map((col) => valueRow(col, C.valueOf(e, col), `col:${col.key}`)).join("")
      + extras.map((f, i) => valueRow({ name: f.name, type: f.type }, f.value, `extra:${i}`)).join("");
    const title = editing === "title"
      ? `<input class="dn-input prj-title-input" id="prj-edit-title" value="${esc(e.title)}" dir="auto" maxlength="120" aria-label="Title">`
      : `<h2 class="prj-pane-title ${edit ? "editable" : ""}" dir="auto" ${edit ? `data-act="edit-title" tabindex="0" role="button" title="Rename"` : ""}>${esc(e.title || "Untitled")}</h2>`;
    const where = [s ? bdi(s.title) : "No section", e.shared_by ? `In ${bdi(e.shared_by)}'s project` : ""].filter(Boolean).join(" · ");
    const body = editing === "body"
      ? `<textarea class="dn-input prj-textarea" id="prj-edit-body" rows="8" dir="auto" placeholder="Details (Markdown)" aria-label="Details">${esc(e.body || "")}</textarea>
         <div class="ibx-btns prj-row-end"><button class="btn-text" data-act="cancel-edit">Cancel</button><button class="btn-primary" data-act="save-body">Save</button></div>`
      : e.body ? `<div class="markdown-body prj-md prj-body-text ${edit ? "editable" : ""}" dir="auto" ${edit ? `data-act="edit-body" tabindex="0" role="button" aria-label="Change the details"` : ""}>${md(e.body)}</div>`
      : edit ? `<button class="btn-text prj-inline-add" data-act="edit-body"><i data-lucide="plus"></i><span>Add details</span></button>` : `<p class="dn-support">No details.</p>`;
    const files = (e.files || []).map((f) => fileHtml(e, f)).join("");
    const moveOptions = [`<option value="">No section</option>`, ...sections().map((x) =>
      `<option value="${esc(x.id)}" ${x.id === e.section_id ? "selected" : ""}>${esc(x.title)}</option>`)].join("");
    const quick = [
      phone ? `<a class="btn-tonal" href="tel:${esc(phone.tel)}"><i data-lucide="phone"></i><span dir="ltr">${esc(phone.value)}</span></a>
               <a class="btn-tonal" href="https://wa.me/${esc(phone.wa)}" target="_blank" rel="noopener noreferrer"><i data-lucide="message-circle"></i><span>WhatsApp</span></a>` : "",
      link ? `<a class="btn-tonal" href="${esc(link)}" target="_blank" rel="noopener noreferrer"><i data-lucide="external-link"></i><span>${esc(C.host(link))}</span></a>` : "",
    ].join("");
    return `
      <header class="prj-pane-head">
        <div class="prj-pane-titles">${title}<span class="prj-pane-where">${where}</span></div>
        <button class="icon-btn" data-act="close-entry" aria-label="Close" title="Close"><i data-lucide="x"></i></button>
      </header>
      <div class="prj-pane-body">
        ${isOption ? `<div class="dn-seg prj-decide" role="radiogroup" aria-label="Decision">${C.DECISIONS.map((d) =>
          `<button class="dn-seg-btn" role="radio" aria-checked="${(e.decision || "") === d}" aria-pressed="${(e.decision || "") === d}" ${edit ? `data-act="decide" data-decision="${d}"` : "disabled"}>${C.decisionLabel(d)}</button>`).join("")}</div>` : ""}
        ${quick ? `<div class="ibx-btns prj-quick">${quick}</div>` : ""}
        ${values ? `<div class="dn-group prj-kvs">${values}</div>` : ""}
        ${e.summary ? `<section class="dn-section"><div class="dn-section-head"><h3 class="dn-section-title">From the link</h3></div><p dir="auto" class="prj-p">${esc(e.summary)}</p></section>` : ""}
        <section class="dn-section"><div class="dn-section-head"><h3 class="dn-section-title">Details</h3></div>${body}</section>
        <section class="dn-section prj-files-block" data-drop="${edit ? "files" : ""}">
          <div class="dn-section-head"><h3 class="dn-section-title">Files</h3>${(e.files || []).length ? `<span class="dn-section-meta">${e.files.length}</span>` : ""}</div>
          ${files ? `<div class="dn-group">${files}</div>` : `<p class="dn-support">${edit ? "No files yet. Drop them here or add them." : "No files."}</p>`}
          ${edit ? `<label class="btn-text prj-upload"><input type="file" multiple data-upload="${esc(e.id)}" hidden><i data-lucide="upload"></i><span>Add files</span></label>` : ""}
        </section>
        ${edit ? `<div class="prj-pane-foot">
          <label class="prj-move"><span class="form-label">Section</span><select class="settings-input" data-act-change="move" aria-label="Section">${moveOptions}</select></label>
          <button class="btn-ghost-danger" data-act="delete-entry"><i data-lucide="trash-2"></i><span>Delete</span></button>
        </div>` : ""}
      </div>`;
  }

  function valueInput(col, v) {
    const val = C.isEmpty(v) ? "" : v;
    let input;
    if (col.type === "checkbox") {
      input = `<select class="settings-input" id="prj-edit-value"><option value="true" ${v === true ? "selected" : ""}>Yes</option><option value="false" ${v !== true ? "selected" : ""}>No</option></select>`;
    } else if (col.type === "select" && col.options?.length) {
      input = `<select class="settings-input" id="prj-edit-value"><option value=""></option>${col.options.map((o) => `<option ${o === val ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    } else {
      const type = col.type === "date" ? "date" : col.type === "url" ? "url" : col.type === "phone" ? "tel" : "text";
      const mode = col.type === "money" || col.type === "number" || col.type === "rating" ? ` inputmode="decimal"` : "";
      input = `<input class="dn-input" id="prj-edit-value" type="${type}"${mode} value="${esc(val)}" dir="auto" aria-label="${esc(col.name)}">`;
    }
    return `<div class="prj-inline-edit">${input}<button class="icon-btn primary" data-act="save-value" aria-label="Save" title="Save"><i data-lucide="check"></i></button><button class="icon-btn" data-act="cancel-edit" aria-label="Cancel" title="Cancel"><i data-lucide="x"></i></button></div>`;
  }

  function fileHtml(e, f) {
    const kind = C.fileKind(f.mime);
    const media = kind === "audio" ? `<audio controls preload="none" src="${esc(f.url)}"></audio>`
      : kind === "video" ? `<video controls preload="metadata" src="${esc(f.url)}"></video>`
      : kind === "image" ? `<a href="${esc(f.url)}" target="_blank" rel="noopener"><img src="${esc(f.url)}" alt="${esc(f.name)}" loading="lazy"></a>` : "";
    return `<div class="prj-file ${kind}">
      <div class="dn-item prj-file-row">
        <span class="dn-item-lead"><i data-lucide="${C.FILE_ICONS[kind]}"></i></span>
        <span class="dn-item-text"><a class="dn-item-title prj-file-name" href="${esc(f.url)}" target="_blank" rel="noopener" dir="auto">${esc(f.name)}</a>
          <span class="dn-item-sub">${esc(C.fileSize(f.size))}${f.source === "whatsapp" ? " · From WhatsApp" : ""}</span></span>
        <span class="dn-item-trail">
          <a class="icon-btn" href="${esc(f.url)}?download=1" aria-label="Download ${esc(f.name)}" title="Download"><i data-lucide="download"></i></a>
          ${canEdit() ? `<button class="icon-btn" data-act="delete-file" data-id="${esc(f.id)}" aria-label="Remove ${esc(f.name)}" title="Remove"><i data-lucide="trash-2"></i></button>` : ""}
        </span>
      </div>
      ${f.note ? `<div class="prj-file-note" dir="auto">${esc(f.note)}</div>` : ""}
      ${media ? `<div class="prj-file-media">${media}</div>` : ""}
      ${f.transcript ? `<details class="prj-transcript"><summary>${(f.mime || "").startsWith("audio/") ? "Transcript" : "Text"}</summary><p dir="auto">${esc(f.transcript)}</p></details>` : ""}
    </div>`;
  }

  // ── Render: the project and section editors (the kit's dialog: a bottom sheet on a phone) ───
  function renderDialog() {
    const box = $("prj-dialog");
    if (!box) return;
    box.classList.toggle("hidden", !S.dialog);
    box.innerHTML = !S.dialog ? "" : `<div class="ibx-modal-card prj-dialog-card" role="dialog" aria-modal="true" aria-labelledby="prj-dialog-title">${
      S.dialog.type === "project" ? projectForm(S.dialog.draft) : sectionForm(S.dialog.draft)}</div>`;
  }

  function projectForm(d) {
    const isNew = !d.id;
    // An existing project's budget is in its owner's currency; a new one's in mine (that of a project of my own).
    const sym = C.currencySymbol(isNew ? (S.list || []).find((p) => !p.shared_by)?.currency : d.currency).trim();
    return `
      <h3 id="prj-dialog-title">${isNew ? "New project" : "Edit project"}</h3>
      <form class="prj-form" data-form="project">
        <label class="ibx-field">Name<input class="dn-input" name="title" value="${esc(d.title || "")}" dir="auto" required maxlength="80" placeholder="Our wedding" autofocus></label>
        <label class="ibx-field">Description<input class="dn-input" name="description" value="${esc(d.description || "")}" dir="auto" maxlength="200" placeholder="One line, optional"></label>
        <div class="ibx-row2">
          <label class="ibx-field">Date<input class="dn-input" type="date" name="target_date" value="${esc(d.target_date || "")}" aria-describedby="prj-date-help"></label>
          <label class="ibx-field">Budget${sym ? ` (${esc(sym)})` : ""}<input class="dn-input" name="budget" inputmode="decimal" value="${d.budget ? esc(d.budget) : ""}" placeholder="Optional"></label>
        </div>
        <p class="dn-support" id="prj-date-help">With a date the project counts down to it; with a budget, what you choose is counted against it.</p>
        <div class="ibx-btns prj-form-acts">
          ${!isNew ? `<button type="button" class="btn-ghost-danger" data-act="delete-project"><i data-lucide="trash-2"></i><span>Delete</span></button><span class="prj-spacer"></span>` : ""}
          <button type="button" class="btn-text" data-act="close-dialog">Cancel</button>
          <button type="submit" class="btn-primary">${isNew ? "Create" : "Save"}</button>
        </div>
      </form>`;
  }

  function sectionForm(d) {
    const isNew = !d.id;
    const cols = d.columns.map((c, i) => `
      <div class="prj-col-row" data-i="${i}">
        <input class="dn-input" data-col="name" value="${esc(c.name)}" dir="auto" placeholder="Column name" aria-label="Column name" maxlength="40">
        <select class="settings-input" data-col="type" aria-label="Type of ${esc(c.name || "column")}">${C.TYPES.filter((t) => t !== "select" || c.type === "select").map((t) => `<option value="${t}" ${t === c.type ? "selected" : ""}>${C.TYPE_LABELS[t]}</option>`).join("")}</select>
        <label class="prj-col-price" title="Counts toward the budget when chosen"><input type="checkbox" data-col="price" ${c.role === "price" ? "checked" : ""}><span>Budget</span></label>
        <button type="button" class="icon-btn" data-act="col-up" data-i="${i}" aria-label="Move up" title="Move up" ${i === 0 ? "disabled" : ""}><i data-lucide="arrow-up"></i></button>
        <button type="button" class="icon-btn" data-act="col-remove" data-i="${i}" aria-label="Remove column" title="Remove column"><i data-lucide="x"></i></button>
      </div>`).join("");
    return `
      <h3 id="prj-dialog-title">${isNew ? "Add section" : "Edit section"}</h3>
      <form class="prj-form" data-form="section">
        <label class="ibx-field">Name<input class="dn-input" name="title" value="${esc(d.title || "")}" dir="auto" required maxlength="60" placeholder="${d.kind === "options" ? "Photographers" : "Ideas"}" autofocus></label>
        <div class="ibx-field"><span>Kind</span><div class="dn-seg prj-kind" role="radiogroup" aria-label="Kind">
          <button type="button" class="dn-seg-btn" role="radio" aria-checked="${d.kind === "options"}" aria-pressed="${d.kind === "options"}" data-act="section-kind" data-kind="options"><i data-lucide="scale"></i><span>A decision</span></button>
          <button type="button" class="dn-seg-btn" role="radio" aria-checked="${d.kind !== "options"}" aria-pressed="${d.kind !== "options"}" data-act="section-kind" data-kind="notes"><i data-lucide="sticky-note"></i><span>Notes</span></button></div>
          <span class="dn-support">${d.kind === "options" ? "Options compared side by side on the columns below." : "Notes, links and files, one per row."}</span></div>
        ${d.kind === "options" ? `<div class="ibx-field"><span>Columns: what every option is compared on</span>
          <div class="prj-cols">${cols}</div>
          <button type="button" class="btn-text prj-col-add" data-act="col-add"><i data-lucide="plus"></i><span>Add column</span></button></div>` : ""}
        <div class="ibx-btns prj-form-acts">
          ${!isNew ? `<button type="button" class="btn-ghost-danger" data-act="delete-section"><i data-lucide="trash-2"></i><span>Delete</span></button><span class="prj-spacer"></span>` : ""}
          <button type="button" class="btn-text" data-act="close-dialog">Cancel</button>
          <button type="submit" class="btn-primary">${isNew ? "Add" : "Save"}</button>
        </div>
      </form>`;
  }

  /** Read the section editor's column rows back into the draft (before re-rendering it). */
  function syncColumns() {
    const d = S.dialog?.draft;
    if (!d || S.dialog.type !== "section") return;
    document.querySelectorAll("#prj-dialog .prj-col-row").forEach((row) => {
      const c = d.columns[Number(row.dataset.i)];
      if (!c) return;
      c.name = row.querySelector('[data-col="name"]').value;
      c.type = row.querySelector('[data-col="type"]').value;
      c.role = row.querySelector('[data-col="price"]').checked ? "price" : "";
    });
    const f = document.querySelector('#prj-dialog [data-form="section"]');
    if (f) d.title = f.title.value;
  }

  // The interface's words, whatever the project's language (a column renamed afterwards keeps its new name).
  const defaultColumns = () => [{ name: "Price", type: "money", role: "price" }, { name: "Phone", type: "phone" }, { name: "Rating", type: "rating" }];

  // ── Menus ─────────────────────────────────────────────────────────────────────────
  function projectMenu(el) {
    const p = project();
    if (!p) return;
    const items = [{ label: "Add section", icon: "plus", onSelect: () => openDialog("section") }];
    if (isOwner()) {
      items.push({ label: "Edit project", icon: "pencil", onSelect: () => openDialog("project") });
      items.push({ label: p.status === "archived" ? "Restore from archive" : "Archive", icon: p.status === "archived" ? "archive-restore" : "archive", onSelect: () => archiveProject(p) });
      items.push(null, { label: "Delete project…", icon: "trash-2", danger: true, onSelect: () => deleteProject(p) });
    }
    A.menu(el, items, { label: "Project actions" });
  }

  function sectionMenu(el, id) {
    const s = section(id);
    if (!s) return;
    A.menu(el, [
      { label: s.summary ? "Edit the summary" : "Write a summary", icon: "sparkles", onSelect: () => { S.summaryEdit = { sectionId: s.id, text: s.summary || "" }; renderPage(); icons(); $("prj-summary-text")?.focus(); } },
      { label: "Edit section", icon: "settings-2", onSelect: () => openDialog("section", s) },
      null,
      { label: "Delete section…", icon: "trash-2", danger: true, onSelect: () => deleteSection(s) },
    ], { label: `${s.title}: actions` });
  }

  function openDialog(type, s) {
    if (type === "project") S.dialog = { type, draft: S.projectId && project() && !s ? { ...project() } : {} };
    else S.dialog = { type, draft: s ? { ...s, columns: (s.columns || []).map((c) => ({ ...c })) } : { kind: "options", title: "", columns: defaultColumns() } };
    renderDialog(); icons(); focusDialog();
  }
  const openNewProject = () => { S.dialog = { type: "project", draft: {} }; renderDialog(); icons(); focusDialog(); };
  function closeDialog() { S.dialog = null; renderDialog(); }
  function focusDialog() { setTimeout(() => $("prj-dialog")?.querySelector("[autofocus], input, button")?.focus(), 30); }

  // ── Actions ───────────────────────────────────────────────────────────────────────
  async function putEntry(e, changes) {
    const r = await api("PUT", `/api/entries/${encodeURIComponent(e.id)}`, changes);
    if (r.status === 200 && r.body?.entry) {
      const i = S.data.entries.findIndex((x) => x.id === e.id);
      if (i >= 0) S.data.entries[i] = r.body.entry;
      return true;
    }
    failed(r, "save");
    return false;
  }

  async function saveValue() {
    const e = entry(S.entryId);
    const s = e && section(e.section_id);
    const key = S.edit || "";
    const input = $("prj-edit-value");
    if (!e || !input) return;
    let col;
    if (key.startsWith("col:")) col = (s?.columns || []).find((c) => c.key === key.slice(4));
    else if (key.startsWith("extra:")) { const f = C.extraFields(e, s)[Number(key.slice(6))]; col = f && { name: f.name, type: f.type || "text" }; }
    if (!col) return;
    const raw = col.type === "checkbox" ? input.value === "true" : input.value;
    S.edit = null;
    if (await putEntry(e, { fields: C.setField(e.fields, col, raw) })) { render(); refreshListQuietly(); } else render();
  }

  async function saveTitle(input) {
    const e = entry(S.entryId);
    if (!e || S.edit !== "title") return;
    const title = input.value.trim();
    S.edit = null;
    if (title && title !== e.title) { await putEntry(e, { title }); render(); } else { renderPane(); icons(); }
  }

  function refreshListQuietly() { loadList().then(() => { renderList(); renderTop(); icons(); }); }

  async function upload(entryId, fileList) {
    const list = [...(fileList || [])];
    if (!list.length) return;
    toast(list.length === 1 ? `Uploading ${list[0].name}…` : `Uploading ${list.length} files…`);
    let ok = 0;
    for (const f of list) {
      const form = new FormData();
      form.append("file", f, f.name);
      const r = await api("POST", `/api/entries/${encodeURIComponent(entryId)}/files`, form);
      if (r.status === 200) ok++; else failed(r, `upload ${f.name}`);
    }
    if (ok) toast(ok === 1 ? "Added the file" : `Added ${ok} files`);
    await refresh({ list: false });
  }

  async function keeperAct(act, id) {
    const url = act === "keep-compile" ? `/api/projects/${encodeURIComponent(S.projectId)}/compile`
      : `/api/suggestions/${encodeURIComponent(id)}/${act === "keep-apply" ? "accept" : "dismiss"}`;
    const r = await api("POST", url, {});
    if (r.status >= 300) { failed(r, act === "keep-compile" ? "read the calls" : "change the proposal"); return; }
    toast(act === "keep-compile" ? (r.body.new ? `${C.plural(r.body.new, "new proposal")}` : "Nothing new in the calls")
      : act === "keep-apply" ? (r.body?.message || "Updated") : "Dismissed");
    await refresh({ list: act === "keep-apply" });
  }

  async function archiveProject(p) {
    const r = await api("PUT", `/api/projects/${encodeURIComponent(p.id)}`, { status: p.status === "archived" ? "active" : "archived" });
    if (r.status === 200) { toast(p.status === "archived" ? "Restored" : "Archived"); S.dialog = null; await refresh(); } else failed(r, "archive it");
  }

  async function deleteProject(p) {
    if (!confirm(`Delete “${p.title}” with everything in it?`)) return;
    const r = await api("DELETE", `/api/projects/${encodeURIComponent(p.id)}`);
    if (r.status === 200) { S.dialog = null; S.projectId = null; S.entryId = null; S.data = null; store.set("dana_project", ""); await refresh(); } else failed(r, "delete it");
  }

  async function deleteSection(s) {
    const n = entries().filter((e) => e.section_id === s.id).length;
    if (!confirm(n ? `Delete the section “${s.title}”? Its ${C.plural(n, "item")} stay in the project.` : `Delete the section “${s.title}”?`)) return;
    const r = await api("DELETE", `/api/sections/${encodeURIComponent(s.id)}`);
    if (r.status === 200) { S.dialog = null; await refresh(); } else failed(r, "delete it");
  }

  function openEntry(id) {
    S.entryId = id; S.edit = null;
    render();
    setTimeout(() => $("prj-pane")?.querySelector(".prj-pane-head > .icon-btn")?.focus(), 30);
  }
  function closeEntry() {
    const id = S.entryId;
    S.entryId = null; S.edit = null;
    render();
    document.querySelector(`#prj-page [data-act="open-entry"][data-id="${CSS.escape(id || "")}"]`)?.focus?.();
  }

  async function onClick(ev) {
    const el = ev.target.closest("[data-act]");
    if (!el || !panel().contains(el)) return;
    // A link inside an option's row (a phone, a site) works as a link, not as opening the row.
    if (ev.target.closest("a[href]") && el.matches("tr[data-act]")) return;
    const act = el.dataset.act;
    const id = el.dataset.id;
    switch (act) {
      case "back": closeProject(); return;
      case "open-project": await openProject(id); return;
      case "new-project": openNewProject(); return;
      case "project-menu": projectMenu(el); return;
      case "section-menu": sectionMenu(el, id); return;
      case "new-section": openDialog("section"); return;
      case "keep-all": S.keeperAll = true; renderPage(); icons(); return;
      case "keep-more": A.menu(el, [{ label: "Dismiss", icon: "x", onSelect: () => keeperAct("keep-dismiss", id) }], { label: "Proposal actions" }); return;
      case "keep-menu": A.menu(el, [{ label: "Read the calls again", icon: "refresh-cw", onSelect: () => keeperAct("keep-compile") }], { label: "From calls" }); return;
      case "keep-apply": await keeperAct(act, id); return;
      case "open-entry": if (S.entryId === id && wide()) closeEntry(); else openEntry(id); return;
      case "close-entry": closeEntry(); return;
      case "close-dialog": closeDialog(); return;
      case "toggle-archived": S.showArchived = !S.showArchived; renderList(); icons(); return;
      case "section-kind": syncColumns(); S.dialog.draft.kind = el.dataset.kind;
        if (el.dataset.kind === "options" && !S.dialog.draft.columns.length) S.dialog.draft.columns = defaultColumns();
        renderDialog(); icons(); return;
      case "col-add": syncColumns(); S.dialog.draft.columns.push({ name: "", type: "text" }); renderDialog(); icons();
        [...document.querySelectorAll('#prj-dialog [data-col="name"]')].pop()?.focus(); return;
      case "col-remove": syncColumns(); S.dialog.draft.columns.splice(Number(el.dataset.i), 1); renderDialog(); icons(); return;
      case "col-up": { syncColumns(); const i = Number(el.dataset.i); const c = S.dialog.draft.columns; [c[i - 1], c[i]] = [c[i], c[i - 1]]; renderDialog(); icons(); return; }
      case "summary-cancel": S.summaryEdit = null; renderPage(); icons(); return;
      case "summary-toggle": if (S.summaryOpen.has(id)) S.summaryOpen.delete(id); else S.summaryOpen.add(id); renderPage(); icons(); return;
      case "summary-save": {
        const text = $("prj-summary-text")?.value ?? "";
        const r = await api("PUT", `/api/sections/${encodeURIComponent(id)}`, { summary: text });
        if (r.status === 200) { S.summaryEdit = null; await refresh({ list: false }); } else failed(r, "save the summary");
        return;
      }
      case "decide": {
        const e = entry(S.entryId);
        const d = el.dataset.decision || "";
        if (e && (e.decision || "") !== d && await putEntry(e, { decision: d })) {
          if (d === "chosen") toast(`Chose ${e.title}`);
          render(); refreshListQuietly();
        }
        return;
      }
      case "edit-title": S.edit = "title"; renderPane(); icons(); $("prj-edit-title")?.focus(); $("prj-edit-title")?.select(); return;
      case "edit-body": S.edit = "body"; renderPane(); icons(); $("prj-edit-body")?.focus(); return;
      case "edit-value": if (S.edit === el.dataset.key) return; S.edit = el.dataset.key; renderPane(); icons(); $("prj-edit-value")?.focus(); return;
      case "cancel-edit": S.edit = null; renderPane(); icons(); return;
      case "save-value": await saveValue(); return;
      case "save-body": {
        const e = entry(S.entryId);
        const text = $("prj-edit-body")?.value ?? "";
        S.edit = null;
        if (e) await putEntry(e, { body: text });
        render();
        return;
      }
      case "delete-entry": {
        const e = entry(S.entryId);
        if (!e || !confirm(`Delete “${e.title}”${e.files?.length ? ` and its ${C.plural(e.files.length, "file")}` : ""}?`)) return;
        const r = await api("DELETE", `/api/entries/${encodeURIComponent(e.id)}`);
        if (r.status === 200) { S.entryId = null; await refresh(); } else failed(r, "delete it");
        return;
      }
      case "delete-file": {
        const e = entry(S.entryId);
        const f = (e?.files || []).find((x) => x.id === id);
        if (!f || !confirm(`Remove “${f.name}”?`)) return;
        const r = await api("DELETE", f.url);
        if (r.status === 200) await refresh({ list: false }); else failed(r, "remove the file");
        return;
      }
      case "delete-project": await deleteProject(S.dialog.draft); return;
      case "delete-section": await deleteSection(S.dialog.draft); return;
      default:
    }
  }

  async function onSubmit(ev) {
    const form = ev.target.closest("[data-form]");
    if (!form || !panel().contains(form)) return;
    ev.preventDefault();
    if (S.busy) return;
    S.busy = true;
    try {
      if (form.dataset.form === "add-entry") {
        const title = form.title.value.trim();
        if (!title) return;
        const s = section(form.dataset.section);
        const r = await api("POST", "/api/entries", { project_id: S.projectId, section_id: s?.id || null, title,
                                                       kind: s?.kind === "options" ? "record" : "note" });
        if (r.status === 200) {
          await refresh();
          // Typing on: the same section's box keeps the focus.
          $("prj-page")?.querySelector(`[data-form="add-entry"][data-section="${CSS.escape(s?.id || "")}"] input`)?.focus();
          if (s?.kind === "options") { S.entryId = r.body.id; render(); }
        } else failed(r, "add it");
      } else if (form.dataset.form === "project") {
        const d = S.dialog.draft;
        const body = { title: form.title.value.trim(), description: form.description.value.trim(),
                       target_date: form.target_date.value || "", budget: form.budget.value.trim() };
        if (!body.title) return;
        const r = d.id ? await api("PUT", `/api/projects/${encodeURIComponent(d.id)}`, body) : await api("POST", "/api/projects", body);
        if (r.status !== 200) { failed(r, "save it"); return; }
        S.dialog = null;
        if (!d.id) { await loadList(); await openProject(r.body.id); } else await refresh();
      } else if (form.dataset.form === "section") {
        syncColumns();
        const d = S.dialog.draft;
        const body = { title: d.title.trim(), kind: d.kind, columns: d.kind === "options" ? C.columnsPayload(d.columns) : [] };
        if (!body.title) return;
        if (d.id && d.kind !== "options") delete body.columns;
        const r = d.id ? await api("PUT", `/api/sections/${encodeURIComponent(d.id)}`, body)
                       : await api("POST", `/api/projects/${encodeURIComponent(S.projectId)}/sections`, body);
        if (r.status !== 200) { failed(r, "save it"); return; }
        S.dialog = null;
        await refresh();
        if (!d.id) $("prj-page")?.querySelector(`[data-section-id="${CSS.escape(r.body.id)}"]`)?.scrollIntoView?.({ block: "start" });
      }
    } finally {
      S.busy = false;
    }
  }

  async function onKey(ev) {
    if (!S.visible) return;
    if (ev.key === "Escape") {
      if (document.querySelector(".dn-menu")) return;   // the menu closes itself first
      if (S.dialog) { closeDialog(); ev.preventDefault(); return; }
      if (S.edit) { S.edit = null; renderPane(); icons(); ev.preventDefault(); return; }
      if (S.summaryEdit) { S.summaryEdit = null; renderPage(); icons(); ev.preventDefault(); return; }
      if (S.entryId) { closeEntry(); ev.preventDefault(); return; }
      return;
    }
    const t = ev.target;
    if (ev.key === "Enter" && t?.id === "prj-edit-value") { ev.preventDefault(); await saveValue(); return; }
    if (ev.key === "Enter" && t?.id === "prj-edit-title") { ev.preventDefault(); await saveTitle(t); return; }
    if ((ev.key === "Enter" || ev.key === " ") && t?.matches?.("[data-act][role=button]")) { ev.preventDefault(); t.click(); }
  }

  async function onChange(ev) {
    const t = ev.target;
    if (t?.dataset?.upload) { await upload(t.dataset.upload, t.files); t.value = ""; return; }
    if (t?.dataset?.actChange === "move") {
      const e = entry(S.entryId);
      if (e && await putEntry(e, { section_id: t.value })) { toast("Moved"); render(); refreshListQuietly(); }
    }
  }

  function onBlur(ev) {
    // Leaving the title input saves it (like Enter).
    if (ev.target?.id === "prj-edit-title") saveTitle(ev.target);
  }

  function bindDrop() {
    const pane = $("prj-pane");
    pane.addEventListener("dragover", (ev) => {
      const zone = ev.target.closest('[data-drop="files"]');
      if (!zone) return;
      ev.preventDefault();
      zone.classList.add("drag");
    });
    pane.addEventListener("dragleave", (ev) => ev.target.closest('[data-drop="files"]')?.classList.remove("drag"));
    pane.addEventListener("drop", (ev) => {
      const zone = ev.target.closest('[data-drop="files"]');
      if (!zone || !S.entryId) return;
      ev.preventDefault();
      zone.classList.remove("drag");
      upload(S.entryId, ev.dataTransfer?.files);
    });
  }

  // ── Wiring ────────────────────────────────────────────────────────────────────────
  function init() {
    const p = panel();
    if (!p) return;
    p.addEventListener("click", onClick);
    p.addEventListener("submit", onSubmit);
    p.addEventListener("change", onChange);
    p.addEventListener("focusout", onBlur);
    document.addEventListener("keydown", onKey);
    $("prj-scrim")?.addEventListener("click", closeEntry);
    $("prj-dialog")?.addEventListener("click", (ev) => { if (ev.target.id === "prj-dialog") closeDialog(); });
    bindDrop();
    // Crossing 840 / 1240 px of panel changes the layout (the header, the selected row, pane or sheet).
    let last = "";
    const relayout = () => {
      const key = `${wide()}${three()}`;
      if (key === last || !S.visible) return;
      last = key;
      render();
    };
    if (typeof ResizeObserver === "function") new ResizeObserver(relayout).observe(p);
    else window.addEventListener("resize", relayout);
  }

  async function show() {
    S.visible = true;
    render();
    await refresh();
  }
  function hide() { S.visible = false; }

  const TEMPLATE = `
    <header class="top-bar prj-top" id="prj-top"></header>
    <div class="prj-body">
      <nav class="prj-list" id="prj-list" aria-label="Projects"></nav>
      <main class="prj-page" id="prj-page"></main>
      <aside class="prj-pane hidden" id="prj-pane" aria-label="Item"></aside>
    </div>
    <div class="prj-scrim hidden" id="prj-scrim"></div>
    <div class="ibx-modal hidden" id="prj-dialog"></div>
  `;

  Dana.panel({
    scripts: ["projects-core.js"],
    start(api) { A = api; C = window.DanaProjectsCore; esc = C.esc; },
    mount(el) {
      if (!el.firstChild) { el.dataset.level = "home"; el.innerHTML = TEMPLATE; init(); }
      show();
    },
    unmount: hide,
  });
})();
