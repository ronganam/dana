/* The MCP servers page (Dana.panel, static/dana.js; docs/mcp.md): the user's servers, one row each with
 * its tools and one visible action (Reconnect; Remove in the row's menu), and the form that adds one
 * (an address and a token; admins can also give a command). From /api/mcp/servers. Below, "Use Dana from
 * other apps": the user's mcp tokens for Dana's own /mcp (Revoke in each row's menu; a new one shown once).
 * Sections of joined rows (docs/design.md); Add is the page's one filled action. */
(() => {
  "use strict";
  let state = { servers: [], canRun: false, error: "", busy: "", tokens: [], fresh: "" };

  function row(api, s) {
    const asks = s.tools.filter((t) => !t.read_only).length;
    const count = s.tools.length ? `${s.tools.length} tool${s.tools.length === 1 ? "" : "s"}${asks ? ` · ${asks} ask${asks === 1 ? "s" : ""} first` : ""}` : "No tools yet";
    const names = s.tools.map((t) => t.tool + (t.read_only ? "" : " (asks first)")).join(", ");
    const where = s.url ? s.url : s.command ? s.command.join(" ") : "a command on the server";
    const problem = s.status === "error" ? `<span class="dn-item-sub mcp-error" dir="auto">Couldn't reach it: ${api.esc(s.error || "")}</span>` : "";
    return `<li class="dn-item" data-server="${api.esc(s.id)}">
      <span class="dn-item-lead"><i data-lucide="${s.status === "error" ? "plug-zap" : "plug"}"></i></span>
      <span class="dn-item-text"><span class="dn-item-title" dir="auto">${api.esc(s.name)}</span>
        <span class="dn-item-sub" title="${api.esc(names)}">${api.esc(count)} · <span dir="ltr">${api.esc(where)}</span></span>${problem}</span>
      <span class="dn-item-trail"><button class="dn-pill small" data-reconnect="${api.esc(s.id)}"${state.busy ? " disabled" : ""}>${state.busy === s.id ? "Reading…" : "Reconnect"}</button>
      <button class="dn-overflow" data-more="${api.esc(s.id)}" aria-label="More for ${api.esc(s.name)}" title="More" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button></span></li>`;
  }

  const section = (title, body, { meta = "", support = "" } = {}) => `<section class="dn-section"><div class="dn-section-head"><h2 class="dn-section-title">${title}</h2>${meta}</div>
    ${support ? `<p class="dn-support mcp-support">${support}</p>` : ""}${body}</section>`;

  function tokensSection(api) {
    const address = `${location.origin}/mcp`;
    const rows = state.tokens.map((t) => `<li class="dn-item"><span class="dn-item-lead"><i data-lucide="key-round"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">Token ${api.esc(t.id)}</span>
        <span class="dn-item-sub">Made ${api.esc(String(t.created_at || "").slice(0, 10))}${t.last_used_at ? ` · used ${api.esc(String(t.last_used_at).slice(0, 10))}` : " · not used yet"}</span></span>
        <span class="dn-item-trail"><button class="dn-overflow" data-token-more="${api.esc(t.id)}" aria-label="More for token ${api.esc(t.id)}" title="More" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button></span></li>`).join("");
    const fresh = state.fresh ? `<div class="mcp-fresh"><p class="mcp-note">Copy it now, it is not shown again:</p><code class="mcp-token" dir="ltr">${api.esc(state.fresh)}</code>
        <p class="mcp-note">Claude Code:</p><code class="mcp-token" dir="ltr">claude mcp add --transport http dana ${api.esc(address)} --header "Authorization: Bearer ${api.esc(state.fresh)}"</code></div>` : "";
    return section("Use Dana from other apps", `${rows ? `<ul class="dn-group">${rows}</ul>` : ""}${fresh}
      <div class="mcp-actions"><button class="btn-tonal" data-new-token${state.busy ? " disabled" : ""}><i data-lucide="plus"></i>New token</button></div>`,
      { support: `Apps that speak MCP (Claude Desktop, Claude Code) reach Dana at <code dir="ltr">${api.esc(address)}</code> with a token made here. It can do what you can in Dana.`,
        meta: state.tokens.length ? `<span class="dn-section-meta">${state.tokens.length}</span>` : "" });
  }

  function draw(el, api) {
    const list = state.servers.length ? `<ul class="dn-group">${state.servers.map((s) => row(api, s)).join("")}</ul>`
      : `<p class="dn-empty">No MCP servers yet. Add one below: its tools become Dana's for you.</p>`;
    const command = state.canRun ? `<label class="mcp-field"><span>Or a command run on this server (admins)</span>
        <input class="settings-input" name="command" dir="ltr" spellcheck="false" placeholder="npx -y @modelcontextprotocol/server-everything"></label>` : "";
    el.innerHTML = `<header class="top-bar"><h1 class="top-bar-title">MCP servers</h1></header>
      <div class="mcp-scroll"><div class="mcp-body">
        ${section("Your servers", list, { meta: state.servers.length ? `<span class="dn-section-meta">${state.servers.length}</span>` : "" })}
        ${section("Add a server", `<form class="mcp-add" data-add>
          <label class="mcp-field"><span>Name</span><input class="settings-input" name="name" required maxlength="40" placeholder="GitHub" dir="auto"></label>
          <label class="mcp-field"><span>Address (streamable HTTP)</span><input class="settings-input" name="url" type="url" dir="ltr" spellcheck="false" placeholder="https://example.com/mcp"></label>
          <label class="mcp-field"><span>Token <em>optional</em></span><input class="settings-input" name="token" type="password" autocomplete="new-password" dir="ltr"></label>
          ${command}
          ${state.error ? `<p class="mcp-error" role="status">${api.esc(state.error)}</p>` : ""}
          <div class="mcp-actions"><button class="btn-primary" type="submit"${state.busy ? " disabled" : ""}>${state.busy === "add" ? "Connecting…" : "Add"}</button></div>
        </form>`, { support: "Tools the server doesn't mark read-only ask you first. What they return is treated as text written by others." })}
        ${tokensSection(api)}</div></div>`;
    api.icons();
  }

  async function load(el, api) {
    const [r, t] = await Promise.all([api.call("/api/mcp/servers"), api.call("/api/mcp/tokens")]);
    state.servers = r.servers; state.canRun = r.can_run_commands; state.tokens = t.tokens;
    draw(el, api);
  }

  Dana.panel({
    async mount(el, api) {
      if (!el.dataset.wired) {
        el.dataset.wired = "1";
        el.addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const f = new FormData(ev.target);
          const command = String(f.get("command") || "").trim();
          const body = command ? { name: f.get("name"), command: command.split(/\s+/) }
            : { name: f.get("name"), url: f.get("url"), token: f.get("token") };
          state.busy = "add"; state.error = ""; draw(el, api);
          try {
            const s = await api.call("/api/mcp/servers", { body });
            api.toast(s.status === "ok" ? `${s.name}: ${s.tools.length} tools` : `${s.name} added, but it couldn't be reached`);
          } catch (e) { state.error = e.message; }
          state.busy = "";
          await load(el, api);
        });
        el.addEventListener("click", async (ev) => {
          const re = ev.target.closest("[data-reconnect]");
          const more = ev.target.closest("[data-more]");
          const tokenMore = ev.target.closest("[data-token-more]");
          if (ev.target.closest("[data-new-token]")) {
            try { state.fresh = (await api.call("/api/mcp/tokens", { method: "POST" })).token; }
            catch (e) { api.toast(e.message); }
            await load(el, api);
          } else if (tokenMore) {
            const id = tokenMore.dataset.tokenMore;
            api.menu(tokenMore, [{ label: "Revoke", danger: true, icon: "trash-2", onSelect: async () => {
              try { await api.call(`/api/mcp/tokens/${encodeURIComponent(id)}`, { method: "DELETE" }); }
              catch (e) { api.toast(e.message); }
              state.fresh = "";
              await load(el, api);
            } }]);
          } else if (re) {
            state.busy = re.dataset.reconnect; draw(el, api);
            try { await api.call(`/api/mcp/servers/${encodeURIComponent(re.dataset.reconnect)}/reconnect`, { method: "POST" }); }
            catch (e) { api.toast(e.message); }
            state.busy = "";
            await load(el, api);
          } else if (more) {
            const id = more.dataset.more;
            api.menu(more, [{ label: "Remove", danger: true, icon: "trash-2", onSelect: async () => {
              try { await api.call(`/api/mcp/servers/${encodeURIComponent(id)}`, { method: "DELETE" }); }
              catch (e) { api.toast(e.message); }
              await load(el, api);
            } }]);
          }
        });
      }
      await load(el, api);
    },
  });
})();
