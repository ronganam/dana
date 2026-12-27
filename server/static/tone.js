/* The theme of this browser and the tone of the day, set on <html> before the first paint: data-theme (light | dark) and
 * data-tone (static/tones.css). `dana_theme`: "day" (the default: light, and dark at night), "system", "dark" or
 * "light". The tone is what the server said last (server/docs/day.md, "Moment"), for an hour and a half; then the
 * clock's. */
(() => {
  "use strict";
  const get = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
  const put = (k, v) => { try { localStorage.setItem(k, v); } catch (_) { /* kept until the page reloads */ } };
  const TONES = ["morning", "day", "evening", "weekend", "event", "night"];
  /** The window bar's colour per tone: light, dark (the canvas of tones.css). */
  const COLOURS = { morning: ["#FFFFFF", "#170E23"], day: ["#FFFFFF", "#0D122B"], evening: ["#FFFFFF", "#0E0B26"], weekend: ["#FFFFFF", "#0E1522"], event: ["#FFFFFF", "#1C0F1C"], night: ["#FFFFFF", "#121030"] };
  const FRESH_MS = 90 * 60000;
  const light = window.matchMedia("(prefers-color-scheme: light)");
  const root = document.documentElement;
  let theme = get("dana_theme") || "day";

  function saidTone() {
    const [tone, at] = String(get("dana_tone") || "").split("|");
    if (TONES.includes(tone) && Date.now() - Number(at) < FRESH_MS) return tone;
    const h = new Date().getHours();
    return h < 5 || h >= 21 ? "night" : h < 10 ? "morning" : h < 17 ? "day" : "evening";
  }
  function paint() {
    const tone = saidTone();
    root.dataset.tone = tone;
    root.dataset.theme = theme === "light" || theme === "dark" ? theme : theme === "system" ? (light.matches ? "light" : "dark") : tone === "night" ? "dark" : "light";
    const bar = COLOURS[tone][root.dataset.theme === "light" ? 0 : 1];
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => { m.content = bar; });
  }
  light.addEventListener?.("change", paint);
  /** The server's word for what the moment is (one of TONES). */
  window.danaTone = (tone) => {
    if (!TONES.includes(tone)) return;
    put("dana_tone", `${tone}|${Date.now()}`);
    paint();
  };
  window.danaTheme = {
    get: () => theme,
    set: (choice) => { theme = choice; put("dana_theme", choice); paint(); },
  };
  paint();
})();
