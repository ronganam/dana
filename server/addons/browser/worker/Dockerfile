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
RUN npx playwright-core install --with-deps --no-shell chromium \
    && apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-core fonts-noto-color-emoji fonts-liberation xvfb \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/* \
    && mkdir -p /data && chown 1001:1001 /data \
    && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix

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
