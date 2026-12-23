# Dana's browser worker: Node + Playwright + Chromium (docs/browser.md, "The worker").
# Published as ghcr.io/ronganam/dana-browser-worker:<Dana version> (amd64 + arm64) by .github/workflows/release.yml.
FROM node:24-bookworm-slim

ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    NODE_ENV=production
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --omit=dev && npm cache clean --force

# Chromium (the full build: it runs headful on Xvfb, src/display.js, so sites see a normal browser) with
# its system libraries, Xvfb, and fonts for Hebrew, Arabic, emoji and CJK pages.
RUN npx patchright-core install --with-deps --no-shell chromium \
    && apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-core fonts-noto-color-emoji fonts-liberation xvfb unzip \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/* \
    && mkdir -p /data && chown 1001:1001 /data \
    && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix

# The ad blocker every session loads (src/main.js: BROWSER_EXTENSIONS): uBlock Origin Lite, pinned and
# checked. Its rules are Chromium's own declarativeNetRequest (no request interception). The worker owns the
# folder: Chromium writes its index of the rules into it (_metadata), and headful it hangs at start when it cannot.
ARG UBOL_VERSION=2026.1204.2038
ARG UBOL_SHA256=d50802f5ebbcd4b3a7d346f1e062e000db2bcf0557d9a314594383419d6038d4
RUN node -e "fetch('https://github.com/uBlockOrigin/uBOL-home/releases/download/' + process.argv[1] + '/uBOLite_' + process.argv[1] + '.chromium.zip').then(async (r) => { if (!r.ok) throw new Error('uBOL download ' + r.status); require('fs').writeFileSync('/tmp/ubol.zip', Buffer.from(await r.arrayBuffer())); })" "$UBOL_VERSION" \
    && echo "$UBOL_SHA256  /tmp/ubol.zip" | sha256sum -c - \
    && mkdir -p /opt/extensions/ublock \
    && unzip -q /tmp/ubol.zip -d /opt/extensions/ublock \
    && chown -R 1001:1001 /opt/extensions \
    && rm /tmp/ubol.zip

# Chromium's own windows (printing, screen sharing, "open this link in an app", save the password…) are off: the
# live view cannot show them and they swallow the page's clicks. Chrome for Testing (amd64) and Chromium (arm64)
# read their policies from different folders.
COPY policies/dana.json /etc/opt/chrome_for_testing/policies/managed/dana.json
COPY policies/dana.json /etc/chromium/policies/managed/dana.json

COPY src ./src

ARG VERSION=dev
ENV BROWSER_WORKER_VERSION=$VERSION \
    BROWSER_DATA=/data \
    PORT=8093 \
    HOME=/tmp

USER 1001:1001
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["node", "-e", "fetch(`http://127.0.0.1:${process.env.PORT}/health`).then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]
CMD ["node", "src/main.js"]
