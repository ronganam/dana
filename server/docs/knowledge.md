# Knowledge: projects and entries

Projects (topics such as a wedding, a trip, a flat hunt), the sections that
organise them (decisions with their options side by side, notes) and the
entries saved in them (notes, records, links, options), with files attached.
Code: `addons/knowledge/`; the `/api/projects*`, `/api/sections*` and
`/api/entries*` handlers and `GET /media/{name}` live in
`addons/knowledge/api.py` and call into the package. Web panel, the addon's
page (`web/`, registered with `Dana.panel`): `web/projects.js` +
`web/projects-core.js` (pure, tested by `bin/test test_web_projects` against
`tests/fixtures/projects_web.json`) + `web/projects.css`. Tests: `bin/test test_project_keeper` (the keeper,
links, keeping photos and receipts), `bin/test test_knowledge_users` (per user,
sharing, media), `bin/test test_knowledge_sections` (sections, decisions,
columns, files, budget, the tools, search, `save_whatsapp_file`, the web fixture),
`bin/test test_db` (the addon's migrations), `bin/test test_addons`.

| Module | What |
|---|---|
| `values.py` | vocabulary (`KINDS`, `STATUSES`, `PRIORITIES`, `FIELD_TYPES`, `SECTION_KINDS`, `DECISIONS`, column roles), normalisation (`clean_value`: a money / number / rating value is a number when it reads as one — "13,400 ₪" → 13400 — and stays text otherwise, e.g. a range; `clean_columns`), row → payload (`serialize_project` / `serialize_entry` / `serialize_section` / `serialize_file` leave out the owner columns and stored file names) |
| `projects.py` | projects for a user (with their stats: sections, decisions made, the committed sum): `visible_sql`, `access`, `list_projects`, `get_project`, `create_project`, `update_project` / `delete_project` (owner only), `writable_project`, `project_tasks`, `active_projects`, `search_titles`; registers the sharing item type `project` |
| `entries.py` | entries for a user: `visible_sql`, `entry_row`, `writable_entry`, `get_entry`, `list_entries`, `entry_previews`, `create_entry` / `update_entry` (also moves an entry to another project) / `delete_entry`, `fts_match_query` / `search_entries` (FTS, below), `matching_ids` / `search_rows` (the search box), `retry_media`, `media_file` |
| `sections.py` | sections of a project: `list_sections`, `get_section`, `find_section` (id or title), `create_section`, `update_section` (renaming a column renames that field in the section's entries), `delete_section` (its entries become loose, or go with it) |
| `files.py` | files on entries (`paths.KNOWLEDGE_FILES_DIR`, table `entry_files`, up to 60 MB each): `add_file` (a file Dana can read, `llm.readable`: audio, a PDF, a photo, text, is read in the background as the owner with `llm.read_file`, purpose `knowledge_file`, into `transcript`), `fill_texts` (reads the files of an entry that have no text yet, waiting up to 90 s), `files_of`, `file_path`, `update_file`, `delete_file`, `forget_entries` (rows and disk files when entries go) |
| `media.py` | link processing: yt-dlp download, transcript (`llm.transcribe`), summary + tags (`llm.complete_json`, purpose `media_summary`), stored on the entry; `file_for` (the `/media/` files) |
| `keeper.py` | the project keeper: `overview` (calls, people, amounts, decisions, tasks, payments, budget, proposals), `entry_updates_for_call` / `compile_from_calls` (proposals from calls), `apply_entry_update` (accepting one, with an Undo), `amount_in` |
| `links.py` | the user's outside items (a money `transaction`) linked to projects and entries: `item`, `link`, `unlink`, `links_of`, `project_links` (table `knowledge_links`, `migrations/m0003_links.py`) |
| `keep.py` | keeping things: `keep_image` (a chat photo on an entry or a new note), `chat_images` (the photos of the current conversation), `keep_receipt` (a receipt / warranty entry linked to a transaction), `receipts_project` |
| `tools.py` | the agent tools: the 14 below plus `get_project_overview`, `update_project_from_calls`, `link_transaction_to_project` and `keep_receipt` (both need `money`), `keep_chat_images`; the 14 (`create_project`, `list_projects`, `list_project_entries`, `get_knowledge_item`, `save_knowledge_item`, `search_knowledge`, `update_project`, `delete_project`, `update_knowledge_item` (`project` moves the entry), `delete_knowledge_item`, `update_entry_file` (rename / note; `remove` asks first: the file leaves the disk, no undo), `create_section`, `update_section` (`columns` merge by key, else name; `"remove": true` drops one), `delete_section` (`confirm`, an Approve card naming it)) and their undos; `record_file_added` registers the undo of a file a tool attached |

## Sections, decisions and files

- **A project** has an optional `target_date` (the panel counts down to it)
  and `budget`, in the owner's currency (`users.currency`, else `CURRENCY`;
  every project payload carries it as `currency`, also through a share, and
  the panel and `list_project_entries` show money in it). `GET /api/projects` adds per project `section_count`,
  `decisions` (options sections), `decided` (those with a chosen option) and
  `committed` (the sum of the chosen options' price column).
- **A section** (`project_sections`) is `notes` (free items) or `options` (a
  decision): it has `columns` — `[{key, name, type, role?, best?, options?}]`,
  types from `FIELD_TYPES` (text, number, money, phone, checkbox, date, url,
  select, rating); `role: "price"` marks the column that counts toward the
  budget; `best` (`low` / `high`) which value the compare view highlights
  (money defaults to low, rating to high) — and a Markdown `summary` (the
  TL;DR, a comparison table, the recommendation). A column's `key` stays when
  it is renamed, and the entries' field follows the new name.
- **An entry** may sit in a section (`section_id`, a section of its own
  project, else 400 `field: section_id`). `update_knowledge_item` with
  `project` (id or title of a project the user can write) moves it: it then
  belongs to that project's owner, its section is cleared unless `section`
  names one of the new project's, and the undo moves it back (while the old
  project is still writable); an option's `decision` is `""`,
  `shortlist`, `chosen` or `rejected`. Its values for the columns are
  ordinary `fields` named like the columns; fields no column names still show
  (as extras). Entries without a section are "Other items".
- **Files** (`entry_files`): uploaded (`POST /api/entries/{id}/files`,
  multipart `file` + `note`; 413 over the limit) or saved from WhatsApp
  (`save_whatsapp_file`, docs/whatsapp.md). `GET
  /api/entries/{id}/files/{file_id}` serves the file to whoever sees the entry: shown
  in the browser when its type cannot carry scripts (a picture, PDF, plain
  text, audio, video), a download for anything else (HTML, SVG, XML) and with
  `?download=1` (`core/served_files.py`); `PUT` changes its `name` / `note`
  / `transcript`, `DELETE` removes it (both need write access). An entry's
  payload lists its `files` with their `url`. A file's `transcript` is the
  text read from it (a recording's transcript, a PDF written out, a photo
  described); `get_knowledge_item` shows it (up to 6,000 characters each) and
  reads a file that has none yet first (an older file, a read that failed).
- **Payloads.** `GET /api/projects/{id}/items` is `{project, sections,
  entries, tasks}`; `POST /api/projects/{id}/sections`, `PUT` / `DELETE
  /api/sections/{id}` (`?with_entries=1` deletes its entries too). Writes
  follow the project's sharing level (below). Old clients that ignore
  sections still see every entry.
- **Dana** keeps a decision as an options section: one entry per option
  (title = the vendor's name, values in the columns, the details in the
  body, files attached), the comparison in the section's summary, and sets
  `decision` only when the user says so (`KNOWLEDGE_GUIDE` in `addon.py`).
  `list_project_entries` prints a project by section with each option's
  values and decision. `update_knowledge_item` changes only what it is given:
  `fields` merge by name (a null value removes one), `body_edits` replace
  exact passages of the body or append; its result names what changed and,
  when a price or decision changed under a written summary, asks to refresh
  it. A quote or contract beats a chat about it: the guide has Dana read the
  newest one before writing its figures.

## The project keeper (`keeper.py`)

A project gathers what happened around it outside knowledge, for the viewer
only (a project shared with someone shows them their own calls and payments):

- **Calls**: the viewer's analysed calls the call analysis tagged with the
  project (`phone_calls.project_id`, set by the phone addon's analysis from
  the active projects in its prompt), newest first, with their date, who
  (their person's name, else the caller), summary and money facts; **people**:
  who those calls were with and how many; **amounts**: every money fact, with
  the amount read from it where a number is written with a currency
  (`amount_in`: "45,000 ₪", "38k ₪", "$1.5k"; "200 guests" is none).
- **Decisions**: the options chosen and rejected, with their price column;
  **tasks**: the project's tasks the viewer can see; **payments**: the
  viewer's transactions linked to it (Links, below).
- **Budget**: `budget`, `committed` (chosen options' prices), `paid` (linked
  spending), `remaining` (budget − paid) and `left_to_pay` (committed − paid).

`GET /api/projects/{id}/keeper` → `{calls, people, amounts, decisions, tasks,
payments, budget, proposals}` (`tests/fixtures/project_keeper_web.json`); 404
for a project the caller cannot see. The web panel draws it as "From calls"
on the project page (paid line, proposals with Apply, people, calls).

**Proposals from calls** are suggestions of kind `entry_update` in the phone
addon's `call_suggestions`, worked out without a model from the call's
contact, number, participants, money facts and summary against the project's
options sections: an option the call names (by title, or by its phone
column's number) gets `set_field` proposals for a phone number it lacks and a
price that differs from its price column, and an `append_note` with what was
agreed (the call's date, title and summary, once); a caller none of the
options is becomes a `new_option` in the only options section (or the one the
call's title, summary or roles name), its phone and price filled. Payload:
`{title, change, project_id, project_title, entry_id?, entry_title,
section_id, section_title, field?, value?, old?, fields?, text?, evidence,
call_id, confidence, description, action_label}`. Two ways in, one compiler:

- a **fresh call**: the phone addon asks `@addon.provide("call_suggestions")`
  of every addon while it turns a new analysis into suggestions (not for a
  backlog recording); knowledge answers with these (confidence 0.8: loud on Now);
- **`update_project_from_calls(project)`** (tool) / `POST
  /api/projects/{id}/compile` → `{calls, new, proposals}`: every call of the
  project at once, oldest first, stored as quiet suggestions (confidence 0.3);
  a proposal made before (pending, accepted or dismissed: same call, change,
  entry / section and field; a new option once per name) is not made again,
  so it never needs retrying call by call.

Accepting one (`POST /api/suggestions/{id}/accept`, the Now card's Apply, the
`accept_call_suggestion` tool, the project page) goes to
`@addon.provide("suggestion_kind:entry_update")` → `apply_entry_update`: the
entry is changed (or created in its section) by the accepting user while they
can still write the project, with an Undo that restores (or deletes) it while
it is unchanged; the Now card's and the tool's Undo also put the suggestion
back to pending. Dismissed ones stay in the suggestions' history.

## Links (`links.py`)

`knowledge_links` (`m0003_links`) links one of the user's outside items to a
project and / or an entry: today a money `transaction` (role `payment`: it
counts toward the project's `paid`; role `receipt`: the entry is its
receipt). A link is its user's (the item's owner) and only they see it; it
can only point at a project or entry they can see and change (else 404 /
403 `read_only`); linking needs the `money` addon (403 `not_connected`).
`GET /api/knowledge/links?ref_type=transaction&ref_id=` → `{links: [{id,
ref_type, ref_id, project_id, entry_id, role, created_at, project_title,
project_icon, entry_title}]}` (what the money detail shows),
`POST /api/knowledge/links {ref_type, ref_id, project_id?, entry_id?, role?}`
→ `{link, undo_id, already}` (201; 200 when it was there),
`DELETE /api/knowledge/links/{id}`. Tool: `link_transaction_to_project`.

## Keep this (`keep.py`)

- **A photo sent in chat** (`/api/images/<name>`, the sender's own: core/images.py)
  is kept as a file on an entry: an existing one, or a new note in a project
  (in a section when given), with an Undo. `POST /api/knowledge/keep {image,
  project_id?, entry_id?, section_id?, title?, note?}` → `{entry_id, file,
  undo_id, created}` (the web chat's **Keep** button under a photo: a menu of
  the user's active projects); the `keep_chat_images` tool keeps the newest
  photo(s) the user sent in the conversation it runs in (read from that
  session's history).
- **A receipt or warranty** for a purchase: `keep_receipt` (tool) / `POST
  /api/knowledge/receipts` (JSON or multipart: `transaction_id`,
  `project_id?`, `warranty_until?`, `note?`, `image?` a chat photo, `file?`)
  → `{entry_id, link, file, undo_id}`: a `record` entry "Receipt · <merchant>"
  with Amount, Date, Merchant and Warranty until, tagged `receipt`, in the
  project given or the user's own "Receipts" project (made on first use),
  linked to the transaction (role `receipt`); the Undo deletes the entry with
  its file and link.

Other addons reach a project's files through a provider (`addons/knowledge/hooks.py`):
`file` answers `file:<file id>` with a file on an entry the user can see
(`send_whatsapp_file` sends it: docs/whatsapp.md).

## The web panel

The Projects place, list-detail on the shell's components (`../../docs/design.md`, `docs/web-design.md`). The
layout follows the panel's width (written as `data-wide` at 840 px and `data-three` at 1240 px on
`#panel-projects`, so the chat pane's share counts):

- **The list**: the place header "Projects" (a count in words, the one **New project** button), the projects
  as joined rows (a Lucide folder in the lead slot, the title, one line: the date and the budget in words
  "12 Mar 2027 · ₪6,800 of ₪40,000", else decisions made or items), archived ones behind "Show archived (n)".
  Wide, the list stays beside the open project and the open one is selected (accent tint and bar); the first
  visit opens the first project. Narrow, one level shows at a time.
- **A project** is one page: its title (in the page header with a back button on a phone), one line with the
  date, the countdown and the budget in words ("₪6,800 of ₪40,000 used", "· ₪2,000 over"), a thin budget bar
  (warm when over), the description; "From calls" (the keeper: paid line, proposals with Apply and Dismiss in
  ⋯, calls, people); then **each section as a section of the page** with its meta in words ("Chosen: X",
  "2 options · not decided", "3 items") and a ⋯ (write / edit the summary, edit section, delete), its
  content one tonal group: the summary (Markdown, folded when long), a decision's **compare table** (one
  option per row, its name and decision word fixed at the start while the values scroll sideways; a column
  per compared value, then notes and files; the best value per column marked "Lowest" / "Best", rejected
  options faded and struck through) or a notes section's rows, and an "Add an option… / Add a note…" row.
  Other items and the project's reminders follow, then one **Add section** text button. The project's ⋯:
  Add section, Edit project, Archive / Restore, Delete.
- **An item** opens in a pane beside the page (840 px and wider; below 1240 px the list makes room) or a bottom
  sheet: its title (click to rename), the section it is in, the decision as a segmented control, Call /
  WhatsApp / the link as tonal buttons, its values as rows edited in place, "From the link", details
  (Markdown, click to edit), files (players for audio / video / images, transcripts, upload by picker or
  drop), moving it to another section and Delete.
- The project and section editors (name, description, date, budget; a section's kind and its columns, their
  types, the budget column) are the kit's dialog (a bottom sheet on a phone).

**Mixed direction.** The chrome is always the interface's language and direction: a Hebrew project title does
not turn its labels, counts or decisions Hebrew, nor mirror the page (nothing detects a title's script). Every
title, value and paragraph of the user's carries `dir="auto"`, names inside the interface's sentences are
`<bdi>`; headings, the description and the compare table's cells keep the interface's start edge
(`-webkit-match-parent`), while the rows of a group follow their title (the shell's text-column rule).

## Per user

- **Projects** belong to the user who created them (`projects.user_id`).
  Titles are not unique. A user sees their own projects plus the ones shared
  with them, and nothing without the `knowledge` addon (HTTP: 403
  `not_connected`; tools not offered).
- **Entries** belong to the owner of their project (`entries.user_id`; an
  entry without a project to its creator) and record who created them
  (`entries.created_by`). They follow their project: whoever sees the project
  sees its entries.
- **Search.** The FTS index `entries_fts` holds every user's entries; every
  query of it (`search_knowledge`, `entries.search_entries`, the search box in
  `core/search.py`) joins `entries` and keeps only the rows the user can see.
  Besides the entry's own text it has a `files` column: each file's name,
  note and `transcript` (the text read from it), one per line (migration
  `m0002_files_in_search`; triggers on `entries` and `entry_files` keep it
  current). `search_entries` matches every word as a word prefix (`"word"*`);
  a Hebrew word also without its leading prefix letter (ה ו ב ל מ ש כ:
  "באביב" finds "אביב") and with one ("צלם" finds "הצלם"); when no entry
  has every word, any word. Each hit carries an FTS `snippet` around it,
  `matched` (the column), `matched_file` (when it is in a file's text),
  `section_title` and the entry's files (one query for all hits);
  `search_knowledge` prints the entry id, project, section, decision and
  that snippet.
- **Media files** (`paths.MEDIA_DIR`, URL `/media/<file>` in
  `entries.media_path`) are served by `GET /media/{name}` only to a user who
  can see an entry with that file (else 404; a file no entry names is never
  served). Range requests work (video seeking). Daily at 04:50 (`media.sweep`)
  the files no entry names are removed once they are a day old: of deleted
  entries and projects, of a link that was changed or processed again, of a
  failed download.
- **Who set the link** (`entries.url_set_by`, migration
  `m0018_entry_url_set_by`; existing rows: the creator): the user who saved the
  entry with its URL or last changed the URL (`update_knowledge_item`, `PUT
  /api/entries/{id}`; sending the same URL back with other changes does not
  count). Never in a payload. The undo of a URL change puts back who had set
  the old URL. A user without `manage_server` setting a URL gets it checked at
  once (`core/outbound.check_url_form`: http(s), a host, no literal
  non-public address, no `localhost`) and refused with 400 `{"error":
  "invalid", "field": "url", "message"}` / a tool error. A link set in work
  for a connected app or in a turn that reads others' words
  (`outbound.untrusted_work`) is stored with no setter and marked as the
  app's: it is never downloaded freely (docs/access.md → Security rules).
- **Media processing** (a link saved with `url`, `POST /api/entries/{id}/retry`)
  runs in the background as the entry's owner (`users.acting_as`), so its model
  calls are that user's usage. Unless both the user who set the link
  (`url_set_by`; unknown, e.g. removed, counts as restricted) and the user who
  saved / retried it have `manage_server`, the download is restricted — also
  when an admin presses Retry on a link a member set (`core/outbound.py`,
  docs/access.md → Security rules): `http` / `https` on a host whose every
  address is public (no loopback / private / link-local / cluster address),
  and yt-dlp through `core/outbound.py`'s `Gate` (every connection it makes,
  redirects and a second lookup of the name included, is checked as it is
  made) with site extractors only (`--use-extractors default,-generic`;
  `media.ytdlp_command`). A refused
  link is logged and the entry keeps the link without media, as after a
  failed download. A URL that is no longer the entry's when processing starts
  is skipped; one changed during the download leaves nothing on the entry. The URL is always passed after `--`.
- **Tasks with a project** (`tasks.project_id`, legacy; and task links of
  `ref_type` `project`) stay governed by their own list: a project shows only
  the tasks the user can see through `tasks` (`project_tasks`, `task_count`,
  both asked of the tasks addon's service: `project_tasks`,
  `project_task_counts`, `project_in_use`); a project never grants access to a
  task, nor a task to a project. The column has no foreign key (the projects
  table is this addon's, the tasks table the tasks addon's): deleting a project
  emits `knowledge.project.deleted` (`project_id`) for its owner, and the tasks
  addon then deletes the owner's tasks that carry it and clears it from
  everyone else's (`service.forget_project`, run in the background).
- **Composers.** The call analysis context lists the current user's active
  projects (`projects.active_projects`); approval cards name a project / entry
  only when the current user can see it.

## Sharing

Item type `project` (docs/access.md, "Sharing"): `share_item(item_type:
'project', item: <title or id>, …)` finds only the caller's own projects (a
title shared with them and also used by one of their own resolves to their
own); `/api/sharing/project/{id}`.

| | owner | `edit` | `read` |
|---|---|---|---|
| see the project, its entries, search hits, media | yes | yes | yes |
| add / change / delete entries, retry a link | yes | yes | no: "This project is shared with you read-only, so nothing in it can be changed." (HTTP 403 `read_only`) |
| rename / change / archive / delete / share the project | yes | no: "Only the owner of the project can change / delete it." (HTTP 403 `owner_only`) | no |

An entry added through an `edit` share belongs to the project's owner and
records who added it. Unsharing hides the project, its entries, its search
hits and its media again (the entries someone added stay in the project).
An undo of an entry change is refused once its user can no longer change the
entry. Deleting a project ends its shares. Payloads (`GET /api/projects`,
`GET /api/projects/{id}/items`, `PUT /api/entries/{id}`) add `shared_by` (the
owner's name) / `access` to shared projects and their entries only; tool
output adds "[shared by …, read-only]" / "Shared by …".

## Connected apps

**Connected apps** (`connector.md`): reads `list_knowledge_projects` (`list_projects`), `list_knowledge_entries` (`list_project_entries`), `search_knowledge`, `get_knowledge_item`; changes `add_knowledge_item` (`save_knowledge_item`), `update_knowledge_item`. Projects, sections, files and deletes are not on the connector. For an app without the tasks add-on, `list_knowledge_projects` leaves out each project's task count; its result (project titles others may have written, a shared project's) is framed as others' text.

**Written by a connected app** (`entries.app_text` and `written_by_app`, knowledge m0004, m0005 and m0006; `core/authorship.py`; docs/connector.md, "Rows an app wrote"): which app wrote each of the title, body, fields, tags and link, per column, and the summary, transcript, tags and title the media pipeline fills from a link an app set (they are that app's words too): a column is the user's once the user writes it, an undo gives it back to whoever wrote it; `get_knowledge_item` shows each app column framed, naming the app; a task made a project's note keeps its app's mark, and a project is never named with an app's words ("From ‹app›"); entry payloads carry `added_by_app` while any column is an app's.
