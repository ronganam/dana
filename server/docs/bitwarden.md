# Bitwarden

With the `bitwarden` add-on, Dana's browser signs in to sites with the logins saved in the user's Bitwarden vault (Bitwarden's own service or a self-hosted Vaultwarden), each time after the user says yes. Code: `addons/bitwarden/`; how the browser uses it: `docs/browser.md`, "Signing in with a saved login". Tests: `addons/bitwarden/tests/test_bitwarden.py` (against a vault Bitwarden's official client made for a made-up account).

It has no tools: no model can list, search or read the vault. It provides `site_logins` (`core.addons.SiteLogins`) to the browser, and any other password manager can do the same from its own add-on.

## Connecting

Addons → Bitwarden: the vault's address, the account's email, the master password and, with two-step login, the code the authenticator app shows (the only two-step method it takes). Dana signs in once (`Addon(sign_in=)`), then forgets the master password and the code. From then on she signs in with the account's **API key**, which needs no master password and no two-step code. Bitwarden's web vault lists her as a device named "Dana".

She must be connected again when the API key or the account's encryption key is rotated; the Addons page and the check say so.

## What is kept

One encrypted credential of the connection (`CREDENTIALS_KEY`, `docs/access.md`): the API key, a device id and **the vault's key**, with the address and the email beside it. The vault itself is held in memory only, still encrypted, for five minutes; single values are opened when they are needed.

**What that means:** the vault's key opens every item of that account, for as long as the account keeps the key. Whoever controls Dana's server (its database *and* its `CREDENTIALS_KEY`) can read the whole vault, without the user's yes: the approval protects from what Dana's models or a web page might do, not from someone who took over the server.

**For less to lose, use a second account.** Make a second Bitwarden / Vaultwarden account for Dana, an organization with one collection, and share into it only the logins she may use; connect that second account. Everything works the same, and nothing else of the vault is within reach. (Vaultwarden has organizations without a paid plan; on Bitwarden's service a free organization has two members and two collections.)

## The vault's keys

`crypto.py`, only what reading takes: master password + email → master key (PBKDF2 or Argon2id, within sane limits, so a hostile server cannot ask for a weak one) → the user key → items, the private key → organizations' keys (RSA-OAEP) → shared items; an item may have its own key. Every value's MAC is checked. Items in formats it does not know are skipped, never guessed at.

## Which logins a page gets

`find(origin)` returns the logins whose saved address fits the page's, by Bitwarden's own rules (`sites.py`): the same base domain unless the item says host, starts with, exact or never; base domains come from the public suffix list in the folder (`public_suffixes.txt`), so `robin.github.io` and `gal.github.io` are two sites; the account's equivalent domains count. Items that match by a regular expression are left out. The match is checked again when the secret is read.

- **Items that ask for the master password** ("Master password re-prompt") are named to the browser and never opened: the user signs in to those by hand. Mark the logins Dana must never use this way.
- **One-time codes** saved in an item (authenticator key) are computed; codes sent by SMS or email are not Dana's to fetch: the user types them.
- **Passkeys** saved in an item work, except those that count their uses: each use would have to be written back, or the site would refuse the user's own next sign-in.
- Dana never writes to the vault.
