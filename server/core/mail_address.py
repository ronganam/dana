"""Whose a mail address is, as far as the address itself tells: a machine that reads nothing, a person at a public
provider, or a business at a domain of its own. Pure."""
from __future__ import annotations

import re

# Domains anybody may have an address at: two addresses there are two people.
PUBLIC = frozenset("""gmail.com googlemail.com outlook.com hotmail.com live.com msn.com yahoo.com ymail.com icloud.com me.com mac.com
aol.com proton.me protonmail.com gmx.com gmx.net walla.com walla.co.il bezeqint.net netvision.net.il 012.net.il zahav.net.il""".split())
_NO_REPLY = re.compile(r"no[-_.]?reply|do[-_.]?not[-_.]?reply|donotreply|mailer-daemon|notifications?@|bounce", re.I)


def unanswerable(address: str) -> bool:
    """Whether mail to ``address`` reaches nobody."""
    return _NO_REPLY.search((address or "")[:254]) is not None


def domain(address: str) -> str:
    """``office@Mail.Noga.example`` → ``mail.noga.example``."""
    return str(address or "").strip().lower().rpartition("@")[2]


def one_business(a: str, b: str) -> bool:
    """Whether two addresses are surely of one sender: the same address, or one domain of a business (also when one of
    them is a part of it: ``mail.noga.example`` and ``noga.example``)."""
    x, y = domain(a), domain(b)
    if not x or not y:
        return False
    if str(a).strip().lower() == str(b).strip().lower():
        return True
    if x in PUBLIC or y in PUBLIC:
        return False
    short, long = sorted((x, y), key=len)
    return "." in short and (short == long or long.endswith("." + short))
