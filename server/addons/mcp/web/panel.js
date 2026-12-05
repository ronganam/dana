/* The MCP servers page (Dana.panel, static/dana.js; docs/mcp.md): the user's servers, one row each with
 * its tools and one visible action (Reconnect; Remove in the row's menu), and the form that adds one
 * (an address and a token; admins can also give a command). From /api/mcp/servers. Below, "Use Dana from
 * other apps": the user's mcp tokens for Dana's own /mcp (Revoke in each row's menu; a new one shown once). */
(() => {
  "use strict";
  let state = { servers: [], canRun: false, error: "", busy: "", tokens: [], fresh: "" };

  function row(api, s) {
    const tools = s.tools.length
      ? `${s.tools.length} tool${s.tools.length === 1 ? "" : "s"}: ${s.tools.map((t) => api.esc(t.tool) + (t.read_only ? "" : " (asks first)")).join(", ")}`
      : "No tools yet";
    const where = s.url ? api.esc(s.url) : s.command ? api.esc(s.command.join(" ")) : "a command on the server";
    const problem = s.status === "error" ? `<span class="dn-row-sub mcp-error" dir="auto">Couldn't reach it: ${api.esc(s.error || "")}</span>` : "";
    return `<li class="dn-row" data-server="${api.esc(s.id)}">
      <span class="dn-row-text"><span class="dn-row-title" dir="auto">${api.esc(s.name)}</span>
        <span class="dn-row-sub" dir="ltr">${where}</span><span class="dn-row-sub" dir="auto">${tools}</span>${problem}</span>
      <button class="btn-secondary" data-reconnect="${api.esc(s.id)}"${state.busy ? " disabled" : ""}>${state.busy === s.id ? "Reading…" : "Reconnect"}</button>
      <button class="icon-btn" data-more="${api.esc(s.id)}" aria-label="More" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button></li>`;
  }

  function tokensSection(api) {
    const address = `${location.origin}/mcp`;
    const rows = state.tokens.map((t) => `<li class="dn-row"><span class="dn-row-text"><span class="dn-row-title">Token ${api.esc(t.id)}</span>
        <span class="dn-row-sub">Made ${api.esc(String(t.created_at || "").slice(0, 10))}${t.last_used_at ? ` · used ${api.esc(String(t.last_used_at).slice(0, 10))}` : " · not used yet"}</span></span>
        <button class="icon-btn" data-token-more="${api.esc(t.id)}" aria-label="More" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button></li>`).join("");
    const fresh = state.fresh ? `<p class="mcp-note">Copy it now, it is not shown again:</p><code class="mcp-token" dir="ltr">${api.esc(state.fresh)}</code>
        <p class="mcp-note">Claude Code: <code dir="ltr">claude mcp add --transport http dana ${api.esc(address)} --header "Authorization: Bearer ${api.esc(state.fresh)}"</code></p>` : "";
    return `<section class="mcp-tokens"><h3>Use Dana from other apps</h3>
      <p class="mcp-note">Apps that speak MCP (Claude Desktop, Claude Code) reach Dana at <code dir="ltr">${api.esc(address)}</code> with a token made here. It can do what you can in Dana.</p>
      ${rows ? `<ul class="dn-rows">${rows}</ul>` : ""}${fresh}
      <button class="btn-secondary" data-new-token${state.busy ? " disabled" : ""}>New token</button></section>`;
  }

  function draw(el, api) {
    const list = state.servers.length ? `<ul class="dn-rows">${state.servers.map((s) => row(api, s)).join("")}</ul>`
      : `<p class="mcp-empty">No MCP servers yet. Add one below: its tools become Dana's for you.</p>`;
    const command = state.canRun ? `<label class="mcp-field"><span>Or a command run on this server (admins)</span>
        <input class="settings-input" name="command" dir="ltr" spellcheck="false" placeholder="npx -y @modelcontextprotocol/server-everything"></label>` : "";
    el.innerHTML = `<header class="top-bar"><span class="top-bar-title">MCP servers</span></header>
      <div class="mcp-body">${list}
        <form class="mcp-add" data-add><h3>Add a server</h3>
          <label class="mcp-field"><span>Name</span><input class="settings-input" name="name" required maxlength="40" placeholder="GitHub"></label>
          <label class="mcp-field"><span>Address (streamable HTTP)</span><input class="settings-input" name="url" type="url" dir="ltr" spellcheck="false" placeholder="https://example.com/mcp"></label>
          <label class="mcp-field"><span>Token <em>optional</em></span><input class="settings-input" name="token" type="password" autocomplete="new-password" dir="ltr"></label>
          ${command}
          <p class="mcp-note">Tools the server doesn't mark read-only ask you first. What they return is treated as text written by others.</p>
          ${state.error ? `<p class="mcp-error" role="status">${api.esc(state.error)}</p>` : ""}
          <button class="btn-primary" type="submit"${state.busy ? " disabled" : ""}>${state.busy === "add" ? "Connecting…" : "Add"}</button>
        </form>${tokensSection(api)}</div>`;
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
