"""Whose a mail address is, as far as the address itself tells: a machine that reads nothing, a person at a public
provider, or a business at a domain of its own. Pure."""
from __future__ import annotations

import re

# Providers with a domain in many countries (yahoo.co.uk, hotmail.fr, gmx.de): the name before the country.
_FAMILY = re.compile(r"(?:yahoo|ymail|rocketmail|hotmail|outlook|live|msn|gmail|googlemail|icloud|aol|gmx|yandex|protonmail|proton|"
                     r"zoho|zohomail|fastmail|tutanota|tuta|laposte|orange|walla|bigpond|btinternet)\.(?:[a-z]{2,5}|[a-z]{2,3}\.[a-z]{2})")
# What is registered under these is somebody else's each time: nobody writes from "co.il" itself.
_SUFFIX = re.compile(r"(?:ac|co|com|edu|gov|muni|net|ne|or|org)\.[a-z]{2}")
# Other domains anybody may have an address at, and the ones services send many businesses' mail from.
_SHARED = frozenset("""me.com mac.com web.de mail.com email.com usa.com post.com europe.com consultant.com myself.com pm.me hey.com
mail.ru inbox.ru list.ru bk.ru internet.ru rambler.ru ya.ru ukr.net i.ua seznam.cz email.cz centrum.cz wp.pl o2.pl onet.pl interia.pl
t-online.de freenet.de arcor.de free.fr sfr.fr wanadoo.fr neuf.fr libero.it virgilio.it tiscali.it alice.it tin.it terra.com.br uol.com.br
bol.com.br telenet.be skynet.be ziggo.nl kpnmail.nl bluewin.ch sapo.pt otenet.gr abv.bg
comcast.net verizon.net att.net sbcglobal.net bellsouth.net cox.net charter.net earthlink.net juno.com optonline.net shaw.ca rogers.com
sky.com talktalk.net virginmedia.com ntlworld.com btopenworld.com optusnet.com.au xtra.co.nz rediffmail.com
qq.com foxmail.com 163.com 126.com sina.com sohu.com naver.com hanmail.net daum.net nate.com
hushmail.com mailbox.org posteo.de posteo.net runbox.com disroot.org riseup.net mailfence.com startmail.com duck.com skiff.com
tutamail.com tuta.io keemail.me mozmail.com privaterelay.appleid.com simplelogin.com mailinator.com yopmail.com
nana.co.il nana10.co.il bezeqint.net netvision.net.il 012.net.il 013.net.il 013net.net 014.net.il 015.net.il 017.net.il 018.net.il zahav.net.il
smile.net.il barak.net.il internet-zahav.net inter.net.il actcom.co.il hotmail.co.il
amazonses.com sendgrid.net mailgun.org mailgun.net mcsv.net mcdlv.net rsgsv.net mailchimpapp.net mandrillapp.com sparkpostmail.com
shopifyemail.com wixemails.com wixsite.com squarespace-mail.com sendinblue.com brevosend.com klaviyomail.com hubspotemail.net
createsend.com constantcontact.com activehosted.com""".split())
_NO_REPLY = re.compile(r"no[-_.]?reply|do[-_.]?not[-_.]?reply|donotreply|mailer-daemon|notifications?@|bounce", re.I)


def unanswerable(address: str) -> bool:
    """Whether mail to ``address`` reaches nobody."""
    return _NO_REPLY.search((address or "")[:254]) is not None


def domain(address: str) -> str:
    """``office@Mail.Noga.example`` → ``mail.noga.example``."""
    return str(address or "").strip().lower().rpartition("@")[2]


def shared(address: str) -> bool:
    """Whether anybody may have an address at this one's domain (or a domain under it): two addresses there are two
    senders. A provider this does not know is taken for a business's own domain."""
    parts = domain(address).split(".")
    under = [".".join(parts[i:]) for i in range(len(parts) - 1)]
    return any(d in _SHARED or _FAMILY.fullmatch(d) for d in under) or _SUFFIX.fullmatch(under[0] if under else "") is not None


def one_business(a: str, b: str) -> bool:
    """Whether two addresses are surely of one sender: the same address, or one domain of a business (also when one of
    them is a part of it: ``mail.noga.example`` and ``noga.example``)."""
    x, y = domain(a), domain(b)
    if not x or not y:
        return False
    if str(a).strip().lower() == str(b).strip().lower():
        return True
    if shared(a) or shared(b):
        return False
    short, long = sorted((x, y), key=len)
    return "." in short and (short == long or long.endswith("." + short))
