"""``browser_accounts``: which account each profile is signed in to, per site (docs/browser.md, "Staying signed
in"). The profile Dana made by herself, "Default", becomes "Personal": the one that carries the user's own
sign-ins (unless they have one of that name already)."""

import sqlite3

VERSION = 2
NAME = "accounts"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE browser_accounts (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        profile_id TEXT NOT NULL REFERENCES browser_profiles(id) ON DELETE CASCADE,
        site TEXT NOT NULL,
        account TEXT NOT NULL DEFAULT '',
        at TEXT NOT NULL
    )""")
    conn.execute("CREATE UNIQUE INDEX idx_browser_accounts_site ON browser_accounts(profile_id, site)")
    conn.execute("UPDATE browser_profiles SET name = 'Personal' WHERE name = 'Default' AND user_id NOT IN "
                 "(SELECT user_id FROM browser_profiles WHERE name = 'Personal' COLLATE NOCASE)")
