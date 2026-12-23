// Passkeys (docs/browser.md, "Passkeys and other windows of the browser"). Chromium asks for a passkey in a
// window of its own, which the live view cannot show and which swallows every click on the page. Each tab gets
// a virtual security key instead, holding nothing: a site that asks hears "no passkey" at once and offers its
// other ways to sign in. A passkey the user released from their password manager takes its place for a
// short while.
import { log, logError } from './log.js';

const EMPTY = { protocol: 'ctap2', transport: 'usb', hasResidentKey: true, hasUserVerification: false, automaticPresenceSimulation: true };
const HOLDER = { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true,
  isUserVerified: true, automaticPresenceSimulation: true, defaultBackupEligibility: true, defaultBackupState: true };
/** How long a released passkey stays usable in the tab. */
export const PASSKEY_MS = 3 * 60_000;

/** The virtual security keys of one tab. */
export class Passkeys {
  constructor() {
    /** @type {import('patchright-core').CDPSession | null} */
    this.cdp = null;
    this.empty = '';
    this.holder = '';
    this.timer = null;
  }

  /**
   * Answer a tab's passkey requests from now on (never throws: without it the tab still works).
   * @param {import('patchright-core').BrowserContext} context
   * @param {import('patchright-core').Page} page
   */
  async attach(context, page) {
    try {
      const cdp = await context.newCDPSession(page);
      await cdp.send('WebAuthn.enable', { enableUI: false });
      this.cdp = cdp;
      await this.deny();
    } catch (e) {
      if (!page.isClosed()) log('passkeys not ready', { error: logError(e) });
    }
  }

  /** The empty key: every request hears "no passkey". */
  async deny() {
    // A site that tries to save a new passkey on it is told nobody was present, so it refuses it: the key is
    // gone when the tab closes, and would lock the user out.
    const { authenticatorId } = await this.cdp.send('WebAuthn.addVirtualAuthenticator', { options: EMPTY });
    await this.cdp.send('WebAuthn.setResponseOverrideBits', { authenticatorId, isBadUP: true });
    this.empty = authenticatorId;
  }

  /**
   * Put a passkey on the tab for {@link PASSKEY_MS}; the site's next request signs in with it.
   * @param {{id: string, rp_id: string, key: string, user_handle: string}} credential base64 parts
   * @returns {Promise<boolean>} whether the tab can use it
   */
  async offer(credential) {
    if (!this.cdp) return false;
    await this.clear();
    const { authenticatorId } = await this.cdp.send('WebAuthn.addVirtualAuthenticator', { options: HOLDER });
    this.holder = authenticatorId;
    this.timer = setTimeout(() => { this.clear().catch(() => {}); }, PASSKEY_MS);
    this.timer.unref();
    // Beside it the empty one would answer first, with "no passkey".
    await this.cdp.send('WebAuthn.removeVirtualAuthenticator', { authenticatorId: this.empty }).catch(() => {});
    // Chromium counts a use before it signs: from -1 the site always hears 0, "this passkey does not count", as
    // password managers say it. A count that moved here would lock the user's own copy out.
    try {
      await this.cdp.send('WebAuthn.addCredential', { authenticatorId, credential: {
        credentialId: credential.id, isResidentCredential: true, rpId: credential.rp_id, privateKey: credential.key,
        ...(credential.user_handle ? { userHandle: credential.user_handle } : {}), signCount: -1,
      } });
    } catch (e) {
      await this.clear();
      throw e;
    }
    return true;
  }

  async clear() {
    clearTimeout(this.timer);
    const id = this.holder;
    this.holder = '';
    if (!id) return;
    await this.cdp?.send('WebAuthn.removeVirtualAuthenticator', { authenticatorId: id }).catch(() => {});
    await this.deny().catch(() => {});
  }
}
