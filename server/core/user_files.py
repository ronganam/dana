"""The files of a person about to be removed from Dana (``core.users.remove``): named while their rows still name
them, deleted once the rows are gone.

Core knows its own (chat pictures, app icons, the sandbox's scratch folder); each add-on names the ones it keeps
(``@addon.removing_user``: recordings, files of entries, browser profiles), whether or not the person, or the
server, has it turned on now. Only what is theirs alone: a file that others keep using is not named. As a guard,
only paths inside the data directory are deleted, and a folder only when it is named by the person's id.
"""

import logging
import shutil
import sqlite3
from pathlib import Path
from typing import List

from core import paths, sandbox
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)


def of(user: User) -> List[Path]:
    """Every file and folder that is only ``user``'s, changing nothing (an add-on that fails is logged and left out)."""
    from core.addons.addon import all_addons  # (imports core.users)
    with connection() as conn:
        images = [r["name"] for r in conn.execute("SELECT name FROM uploaded_images WHERE user_id = ?", (user.id,))]
    found = [paths.IMAGES_DIR / name for name in images] + [paths.APP_ICONS_DIR / user.id, sandbox.SCRATCH_DIR / user.id]
    for hook in (h for a in all_addons() for h in a.hooks if h.kind == "removing_user"):
        try:
            found.extend(Path(p) for p in hook.func(user) or ())
        except Exception:
            logger.error(f"The {hook.addon} addon did not name the files of user {user.id}", exc_info=True)
    return found


def leaving(user: User, conn: sqlite3.Connection) -> None:
    """Every add-on clears what points at ``user``'s rows from others' (``@addon.user_leaves``), on ``conn``, the
    transaction that removes them: nothing is changed when the removal fails."""
    from core.addons.addon import all_addons  # (imports core.users)
    for hook in (h for a in all_addons() for h in a.hooks if h.kind == "user_leaves"):
        try:
            hook.func(user, conn)
        except Exception:
            logger.error(f"The {hook.addon} addon failed as user {user.id} was removed", exc_info=True)


def _may_delete(user: User, path: Path) -> bool:
    data = paths.DATA_DIR.resolve()
    real = path.resolve()
    if path.is_symlink() or not real.is_relative_to(data) or real == data:
        return False
    if path.is_dir():
        return real.name == user.id
    return real.parent != data or user.id in real.name


def delete(user: User, found: List[Path]) -> None:
    """Delete what :func:`of` named."""
    for path in found:
        if not path.exists():
            continue
        if not _may_delete(user, path):
            logger.error(f"Not deleted with user {user.id}: {path}")
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as e:
            logger.error(f"Could not delete {path} of user {user.id}: {e}")
