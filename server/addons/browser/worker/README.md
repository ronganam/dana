# Browser worker

The sidecar of Dana's `browser` add-on: Node 24, `patchright-core` (Playwright without the page-visible automation leaks) and its Chromium. It opens browser
sessions (a persistent profile, or a fresh sandbox), runs the browsing actions Dana sends, streams a
live view over a WebSocket, and sends every request of every browser through its own egress proxy
(loopback and link-local refused; private ranges only with LAN on). The contract — routes, actions,
messages, the proxy's rules — is `server/docs/browser.md`, "The worker".

Published as `ghcr.io/ronganam/dana-browser-worker:<Dana version>` (amd64 + arm64) by the release
workflow; Dana reaches it on `127.0.0.1:8093` with the key in `<data>/browser/worker.key`.

| File | What |
|---|---|
| `src/main.js` | start from the environment (`BROWSER_DATA`, `PORT`, `HOST`, `BROWSER_MAX_SESSIONS`) |
| `src/worker.js` | start a worker: folders, proxy, sessions, API |
| `src/server.js` | the HTTP API and the live view's WebSocket upgrade |
| `src/sessions.js` | sessions: Chromium, tabs, dialogs, downloads, the idle safety net (60 min) |
| `src/actions.js` | the actions, snapshot, text, screenshot; settling after each action |
| `src/passkeys.js` | each tab's virtual security key: a passkey request never opens a window over the page |
| `src/cookies.js` | a profile's session cookies, kept when its browser closes |
| `policies/dana.json` | Chromium's own windows turned off (printing, screen sharing, saving passwords, device pickers) |
| `src/view.js` | the live view: CDP screencast, viewers' input |
| `src/proxy.js`, `src/ip.js` | the egress proxy and its address rules |
| `src/display.js` | the virtual screen (Xvfb) Chromium runs headful on |
| `src/key.js`, `src/paths.js`, `src/keys.js`, `src/messages.js` | the key, path checks, key codes, message checks |

## Run it locally

```bash
npm ci
npx patchright-core install chromium        # once: the Chromium of this patchright-core
mkdir -p /tmp/bw && node -e "process.stdout.write(require('crypto').randomBytes(32).toString('hex'))" > /tmp/bw/worker.key
BROWSER_DATA=/tmp/bw PORT=8093 npm start
curl -s localhost:8093/health
curl -s -H "X-Browser-Key: $(cat /tmp/bw/worker.key)" -X POST localhost:8093/sessions \
  -d '{"id": "s1", "owner": {"user": "u1", "profile": null}, "profile_dir": null, "viewport": {"width": 1280, "height": 800}, "lan": false}'
```

Or the image: `docker build -t dana-browser-worker .` and
`docker run --network host -v /tmp/bw:/data dana-browser-worker` (it runs as uid 1001, like Dana).

## Tests

`npm test` (also run by the server's `bin/test`). The pure tests always run; `test_browser.mjs` needs
`node_modules` and Chromium and skips without them.
