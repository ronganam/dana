// A virtual screen (Xvfb) for Chromium (docs/browser.md, "The worker"): the browser runs headful, as
// a normal Chromium, so it does not announce itself as HeadlessChrome to sites (Google's reCAPTCHA
// kept asking without end). Without Xvfb (a developer machine) the worker stays headless.
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { log } from './log.js';

const XVFB = ['/usr/bin/Xvfb', '/usr/local/bin/Xvfb'];

/**
 * Start Xvfb on a free display and point DISPLAY at it.
 * @param {{width?: number, height?: number}} [size] the screen (larger than any viewport)
 * @returns {Promise<{display: string, stop: () => void} | null>} null when there is no Xvfb
 */
export async function startDisplay(size = {}) {
  const bin = XVFB.find((p) => existsSync(p));
  if (!bin) return null;
  const screen = `${size.width ?? 1920}x${size.height ?? 1080}x24`;
  // -displayfd: Xvfb picks a free display and writes its number to fd 3 once it accepts clients.
  const child = spawn(bin, ['-displayfd', '3', '-screen', '0', screen, '-nolisten', 'tcp', '-ac'],
    { stdio: ['ignore', 'ignore', 'pipe', 'pipe'] });
  let stderr = '';
  child.stderr.on('data', (d) => { stderr = (stderr + d).slice(-2000); });
  const number = await new Promise((resolve, reject) => {
    let out = '';
    const timer = setTimeout(() => reject(new Error('Xvfb did not start in 10 s')), 10_000);
    child.stdio[3].on('data', (d) => {
      out += d;
      if (out.includes('\n')) { clearTimeout(timer); resolve(out.trim()); }
    });
    child.once('exit', (code) => { clearTimeout(timer); reject(new Error(`Xvfb exited (${code}): ${stderr.trim()}`)); });
  });
  const display = `:${number}`;
  process.env.DISPLAY = display;
  child.on('exit', (code) => {
    // Chromium cannot draw any more: let the container restart rather than run without a screen.
    log('display lost', { display, code, stderr: stderr.trim().slice(-300) });
    process.exit(1);
  });
  return {
    display,
    stop() {
      child.removeAllListeners('exit');
      child.kill('SIGTERM');
    },
  };
}
