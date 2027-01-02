"""Storing a sync's result: accounts and transactions (docs/money.md, "Ingest"); an investment
account's portfolio goes to ``portfolio.py``, a meal card's charges to ``meals.py``.

A provider returns accounts in money's ingest format (docs/money.md, "Ingest
format"): ``accountNumber``, ``balance`` and ``txns`` (the shape of
``israeli-bank-scrapers``, which any provider can produce). :func:`apply`
stores them for one source in one transaction: accounts upserted by
``(user, company, number)``, transactions by ``(account, ext_key)``; a row that
comes back under another key (a ``pending`` one that settled, one a statement
file brought first) keeps its id and everything the user said about it, and the
account's other ``pending`` rows not in this pull are removed. Text is scrubbed before
it is stored (card numbers, and the personal numbers providers register);
amounts become signed agorot; dates (instants; a scraper's UTC instant of
local midnight) become local dates. A category comes only from the user's
rules here; classification runs later, from a hook."""

import datetime
import hashlib
import json
import logging
import re
import unicodedata
import uuid
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core import clock
from core.users import User
from addons.money import meals, portfolio, providers, store

logger = logging.getLogger(__name__)

CURRENCIES = {"₪": "ILS", "$": "USD", "€": "EUR"}

# Fields of a stored transaction a later pull may change (never category / merchant / flow / note).
_SCRAPED = ("status", "occurred_at", "purchase_date", "charge_date", "amount", "orig_amount", "orig_currency",
            "description", "merchant_key", "memo", "installment_number", "installment_total")
# A pending row settles with a purchase date at most this many days away.
SETTLE_DAYS = 2
# ... and this many hours, when both times are known (as signals.SCRAPED_HOURS).
SETTLE_HOURS = 12
# A payment notification's time is this close to the site's.
SAME_TIME_MINUTES = 10

# --- Scrubbing ------------------------------------------------------------------------------

_CARD = re.compile(r"(?<!\d)\d{4}([ -]?)\d{4}\1\d{4}\1\d{4}(?!\d)")


def keep_last3(text: str) -> str:
    """A number as ``••••`` + its last 3 digits."""
    digits = re.sub(r"\D", "", text)
    return "••••" + digits[-3:]


def _redact(text: str, redaction: providers.Redaction) -> str:
    def one(match: "re.Match[str]") -> str:
        masked = redaction.mask(match.group(0))
        return match.group(0) if masked is None else masked
    return redaction.pattern.sub(one, text)


def scrub(text: str) -> str:
    """``text`` without card numbers (→ ``••••`` + their last 3 digits) and the personal
    numbers loaded providers mask (``providers.redactions``: ID numbers, account numbers). Names stay."""
    if not text:
        return text
    text = _CARD.sub(lambda m: keep_last3(m.group(0)), text)
    for redaction in providers.redactions():
        text = _redact(text, redaction)
    return text


def scrub_value(value: Any) -> Any:
    """:func:`scrub` applied to every string in a JSON value (and to integers
    that are a card number or a masked personal number)."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        s = str(value)
        masked = scrub(s)
        return masked if masked != s else value
    if isinstance(value, dict):
        return {k: scrub_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_value(v) for v in value]
    return value


# --- Merchant keys --------------------------------------------------------------------------

_QUOTES = re.compile(r"[\"'`׳״]")
_PUNCT = re.compile(r"[^\w\s]")


def merchant_key(text: str) -> str:
    """A description reduced for matching: lower case, quotes dropped, other
    punctuation as spaces, number-only tokens (branch numbers) removed,
    spaces collapsed ("רמי לוי - חולון 123" → "רמי לוי חולון")."""
    s = unicodedata.normalize("NFKC", text or "").casefold()
    s = _QUOTES.sub("", s)
    s = _PUNCT.sub(" ", s).replace("_", " ")
    return " ".join(t for t in s.split() if not t.isdigit())


PAYEE_MAX = 60


def transfer_payee(company: Optional[providers.Company], memo: Optional[str]) -> Optional[Tuple[str, str]]:
    """``(payee, purpose)`` from a bank transfer's note, as the company's ``transfer_note`` reads it
    (the user typed both in the bank's app when sending the money); None when the company reads none
    or the note is not one."""
    if company is None or company.transfer_note is None or not memo:
        return None
    found = company.transfer_note(memo)
    if not found:
        return None
    payee = " ".join(found[0].split())[:PAYEE_MAX].strip()
    purpose = " ".join((found[1] or "").split())[:120].strip()
    return (payee, purpose) if payee and merchant_key(payee) else None


def clean_payee(payee: str) -> str:
    """A payee as a display name: without the legal suffix ("בית ההשקעות הראשון בע"מ" → "בית ההשקעות הראשון")."""
    name = re.sub(r"\s*\b(בע(?:[\"'״]?מ)?|בעמ|ltd\.?|inc\.?)\s*$", "", payee or "", flags=re.I).strip(" .,-")
    return name or (payee or "").strip()


# --- Values ---------------------------------------------------------------------------------

def agorot(value: Any) -> Optional[int]:
    """A shekel amount as integer agorot (rounded half up), None when missing."""
    if value is None or value == "":
        return None
    try:
        return int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


def currency(value: Any) -> Optional[str]:
    """``₪`` → ILS, ``$`` → USD, ``€`` → EUR; anything else as given."""
    if value is None:
        return None
    text = str(value).strip()
    return CURRENCIES.get(text, text) or None


def _instant(value: Any) -> Optional[datetime.datetime]:
    """An ISO instant (``…Z``) in the server's zone; a naive value is taken as UTC."""
    if not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(clock.get_timezone())


def _local_naive(value: Any) -> Optional[datetime.datetime]:
    """A local time (``purchaseDate``; naive = the server's zone) in the server's zone."""
    if not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt.replace(tzinfo=clock.get_timezone()) if dt.tzinfo is None else dt.astimezone(clock.get_timezone())


def _when(dt: datetime.datetime) -> Optional[str]:
    """The exact time, when there is one (not local midnight)."""
    return None if dt.time() == datetime.time(0, 0) else dt.isoformat(timespec="seconds")


def _int(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


# Format fields that are not the site's: left out of the stored ``raw``.
_NOT_RAW = ("purchaseDate",)


def _row(txn: Mapping[str, Any], company: Optional[providers.Company] = None) -> Optional[Dict[str, Any]]:
    """The stored fields of one scraped transaction (no ext_key yet); None when it has no date or amount."""
    when = _instant(txn.get("date"))
    amount = agorot(txn.get("chargedAmount"))
    if amount is None:
        amount = agorot(txn.get("originalAmount"))
    if when is None or amount is None:
        return None
    installments = txn.get("installments") if isinstance(txn.get("installments"), dict) else {}
    purchase, occurred = when.date(), _when(when)
    bought = _local_naive(txn.get("purchaseDate"))
    if bought is not None:  # the provider knows the purchase when ``date`` is another day (an installment's month)
        purchase, occurred = bought.date(), _when(bought)
    charged = _instant(txn.get("processedDate"))
    description = scrub(str(txn.get("description") or "")).strip()
    memo = scrub(str(txn.get("memo") or "")).strip()
    # A transfer the user sent is about its payee, not the bank's generic line: the payee is
    # its merchant (memory and "always for this payee" rules then work per payee).
    payee = transfer_payee(company, memo) if amount < 0 else None
    key = merchant_key(payee[0]) if payee else merchant_key(description)
    return {
        "status": "pending" if txn.get("status") == "pending" else "completed",
        "occurred_at": occurred, "purchase_date": purchase.isoformat(),
        "charge_date": charged.date().isoformat() if charged else None,
        "amount": amount, "orig_amount": agorot(txn.get("originalAmount")),
        "orig_currency": currency(txn.get("originalCurrency")),
        "description": description, "merchant_key": key, "memo": memo or None, "payee": payee[0] if payee else None,
        "installment_number": _int(installments.get("number")), "installment_total": _int(installments.get("total")),
        "raw": json.dumps(scrub_value({k: v for k, v in txn.items() if k not in _NOT_RAW}), ensure_ascii=False,
                          sort_keys=True),
        "_identifier": txn.get("identifier"),
    }


def _hash(row: Mapping[str, Any]) -> str:
    """The row's identity for sites without a stable id (scrubbed text: nothing secret is hashed)."""
    parts = (row["purchase_date"], row["charge_date"] or "", str(row["amount"]), row["description"], row["memo"] or "")
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def _assign_keys(company: providers.Company, rows: Sequence[Dict[str, Any]]) -> None:
    """Give each row of one account's pull its ``ext_key`` (unique within the pull): from the site's
    ``identifier`` when the company's are stable (``id_key``), else from a hash of the row and a number
    (``twins``: the hash, None with an identifier)."""
    occurrences: Counter = Counter()
    used = set()
    for row in sorted(rows, key=lambda r: r["status"] == "pending"):  # settled ones keep the first numbers
        identifier = row.pop("_identifier", None)
        row["twins"] = None
        if company.id_key and identifier not in (None, ""):
            key = f"{company.id_key}:{identifier}:{row['installment_number'] or 0}"
        else:
            base = f"{company.hash_key}:{_hash(row)}"
            key = f"{base}:{occurrences[base]}"
            occurrences[base] += 1
            row["twins"] = base
        if key in used:  # a site repeating an id within one pull: keep both rows
            n = 1
            while f"{key}#{n}" in used:
                n += 1
            key = f"{key}#{n}"
        used.add(key)
        row["ext_key"] = key


def fingerprint(date: str, amount: int, description: str) -> Tuple[str, int, str]:
    """What makes two statement rows the same: the date, the amount and the description's merchant key."""
    return date, amount, merchant_key(description)


# --- Storing --------------------------------------------------------------------------------

def _upsert_account(conn, user: User, source_id: str, company: providers.Company, number: str,
                    balance: Optional[int], next_charge: Optional[int], next_charge_date: Optional[str],
                    has_balance: bool, now: str) -> str:
    row = conn.execute("SELECT id FROM money_accounts WHERE user_id = ? AND company = ? AND number = ?",
                       (user.id, company.id, number)).fetchone()
    if row is None:
        account_id = uuid.uuid4().hex
        conn.execute(
            "INSERT INTO money_accounts (id, user_id, source_id, company, kind, number, balance, balance_at, "
            "next_charge, next_charge_date, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (account_id, user.id, source_id, company.id, company.kind, number, balance, now if has_balance else None,
             next_charge, next_charge_date, now, now))
        return account_id
    account_id = row["id"]
    # scoped: the account found by user_id above
    conn.execute("UPDATE money_accounts SET source_id = ?, kind = ?, updated_at = ? WHERE id = ?",
                 (source_id, company.kind, now, account_id))
    if has_balance:
        # scoped: the account found by user_id above
        conn.execute("UPDATE money_accounts SET balance = ?, balance_at = ?, next_charge = ?, next_charge_date = ? "
                     "WHERE id = ?", (balance, now, next_charge, next_charge_date, account_id))
    return account_id


def apply(user: User, source: Mapping[str, Any], accounts: Sequence[Mapping[str, Any]]) -> Dict[str, List[str]]:
    """Store one sync's ``accounts`` for ``source`` (its ``id`` and ``company``), as one transaction.

    Returns:
        ``{"new": [transaction ids], "changed": [transaction ids], "accounts": [account ids]}``.

    Raises:
        UnknownCompany: no loaded provider brings the source's company.
    """
    company = providers.company(str(source["company"]))
    if company is None:
        raise providers.UnknownCompany(f"Unknown company {source['company']!r}")
    today = clock.now().date().isoformat()
    now = store.now_iso()
    out: Dict[str, List[str]] = {"new": [], "changed": [], "accounts": []}
    with store.db() as conn:
        rules = rules_of(conn, user)
        for account in accounts:
            if company.kind == "investment":
                account_id = portfolio.store_account(conn, user, str(source["id"]), company, account, now)
                if account_id:
                    out["accounts"].append(account_id)
                continue
            if company.kind == "meal":
                account_id = meals.store_account(conn, user, str(source["id"]), company, account, now)
                if account_id:
                    out["accounts"].append(account_id)
                continue
            number = str(account.get("accountNumber") or "").strip()
            if not number:
                logger.warning(f"Money ingest for source {source['id']}: an account without a number was skipped")
                continue
            rows = [r for r in (_row(t, company) for t in account.get("txns") or []) if r is not None]
            skipped = len(account.get("txns") or []) - len(rows)
            if skipped:
                logger.warning(f"Money ingest for source {source['id']}: {skipped} row(s) without a date or amount")
            _assign_keys(company, rows)
            raw_balance = agorot(account.get("balance"))
            has_balance = raw_balance is not None
            balance = next_charge = None
            next_charge_date = None
            if company.kind == "bank":
                balance = raw_balance
            elif has_balance:
                next_charge = abs(raw_balance or 0)
                upcoming = sorted(r["charge_date"] for r in rows if r["charge_date"] and r["charge_date"] >= today)
                next_charge_date = upcoming[0] if upcoming else None
            account_id = _upsert_account(conn, user, str(source["id"]), company, number, balance, next_charge,
                                         next_charge_date, has_balance, now)
            out["accounts"].append(account_id)
            _store_rows(conn, user, account_id, rows, rules, now, out)
    return out


def _rule(row: Mapping[str, Any], rules: Mapping[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return rules.get(row["merchant_key"]) if row["merchant_key"] else None


def _name(row: Mapping[str, Any], rule: Optional[Mapping[str, Any]]) -> str:
    return (rule or {}).get("merchant") or clean_payee(row.get("payee") or "") or row["description"]


def insert_row(conn, user: User, account_id: str, row: Mapping[str, Any], rules: Mapping[str, Dict[str, Any]],
               now: str) -> str:
    """Insert one statement row (the fields :func:`_row` gives, with its ``ext_key``) into ``account_id``,
    with the category and name of the user's rule for its merchant key when there is one; returns its id.
    The caller checked the account is the user's."""
    txn_id = uuid.uuid4().hex
    rule = _rule(row, rules)
    category = rule["category"] if rule and rule.get("category") else None
    conn.execute(
        "INSERT INTO money_transactions (id, user_id, account_id, ext_key, source, status, occurred_at, "
        "purchase_date, charge_date, amount, orig_amount, orig_currency, description, merchant, merchant_key, "
        "memo, category, category_source, flow, installment_number, installment_total, raw, created_at, "
        "updated_at) VALUES (?, ?, ?, ?, 'scrape', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (txn_id, user.id, account_id, row["ext_key"], row["status"], row["occurred_at"], row["purchase_date"],
         row["charge_date"], row["amount"], row["orig_amount"], row["orig_currency"], row["description"],
         _name(row, rule), row["merchant_key"],
         row["memo"], category, "rule" if category else None, (rule or {}).get("flow"), row["installment_number"],
         row["installment_total"], row["raw"], now, now))
    return txn_id


def rules_of(conn, user: User) -> Dict[str, Dict[str, Any]]:
    """The user's merchant rules by merchant key (applied to new rows)."""
    return {r["merchant_key"]: dict(r) for r in conn.execute(
        "SELECT merchant_key, category, merchant, flow FROM money_rules WHERE user_id = ?", (user.id,))}


def _changes(old: Mapping[str, Any], row: Mapping[str, Any]) -> Dict[str, Any]:
    """The scraped fields that differ; the time a payment notification gave stays when the site has none."""
    return {k: row[k] for k in _SCRAPED if old.get(k) != row[k] and not (k == "occurred_at" and row[k] is None)}


def _moments_apart(old: Mapping[str, Any], row: Mapping[str, Any]) -> Optional[float]:
    """Seconds between the exact times of two rows, None when one has none."""
    a, b = store.parse(old["occurred_at"]), store.parse(row["occurred_at"])
    return abs((a - b).total_seconds()) if a and b else None


def _settles(old: Mapping[str, Any], row: Mapping[str, Any]) -> Optional[Tuple[int, ...]]:
    """How well ``row`` of a pull fits the pending row ``old`` under another key (lower: better), None when it
    cannot be it. ``(not the same time, name, when, other payments, payment number, other memo than it had)``; ``when``:
    0 the same time, 1 a few minutes apart (a notification's time), 2 the same day with a time missing, 3 further.

    The original amount and currency decide (a pending foreign purchase has its foreign ``amount``, one in
    payments its whole price, a pending refund a purchase's sign), else the amount. The name must be the same
    or cut short; a settled row of the very same time may have any name. Further apart than
    :data:`SETTLE_DAYS`, or :data:`SETTLE_HOURS` when both times are known, it is another charge; so is a row
    still pending on another day or at another time."""
    if None in (old["orig_amount"], row["orig_amount"]):
        if old["amount"] != row["amount"]:
            return None
    elif (old["orig_amount"], old["orig_currency"]) != (row["orig_amount"], row["orig_currency"]):
        return None
    days = abs((datetime.date.fromisoformat(old["purchase_date"])
                - datetime.date.fromisoformat(row["purchase_date"])).days)
    apart = _moments_apart(old, row)
    if days > SETTLE_DAYS or (apart is not None and apart > SETTLE_HOURS * 3600):
        return None
    if apart is not None:
        when = 0 if apart == 0 else 1 if apart <= SAME_TIME_MINUTES * 60 else 3
    else:
        when = 2 if days == 0 else 3
    if when == 3 and row["status"] == "pending":
        return None
    a, b = old["merchant_key"] or "", row["merchant_key"] or ""
    if a == b:
        name = 0
    elif min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)):
        name = 1
    elif row["status"] == "completed" and when == 0:
        name = 2
    else:
        return None
    return (int(when != 0), name, when, int((old["installment_total"] or 0) != (row["installment_total"] or 0)),
            row["installment_number"] or 0, int(bool(old["memo"]) and old["memo"] != row["memo"]))


def _pair(olds: Sequence[Dict[str, Any]], rows: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]],
                                                                                 Dict[str, Dict[str, Any]]]:
    """``(certain, unsure)``: the pending row each of ``rows`` is, by the row's ``ext_key``, each used once.
    Certain: the two fit each other better than either fits any other still open. Unsure: a charge the account
    had, but which of several that fit equally cannot be told (the same day, amount and name)."""
    open_ = {(i, j): rank for i, old in enumerate(olds) for j, row in enumerate(rows)
             if (rank := _settles(old, row)) is not None}
    certain: Dict[str, Dict[str, Any]] = {}
    while True:
        best = [(i, j) for (i, j), rank in open_.items()
                if all(rank < other for (a, b), other in open_.items() if (a == i) != (b == j))]
        if not best:
            break
        for i, j in best:
            certain[rows[j]["ext_key"]] = olds[i]
            open_ = {(a, b): r for (a, b), r in open_.items() if a != i and b != j}
    unsure: Dict[str, Dict[str, Any]] = {}
    used = set()
    for rank, i, j in sorted((rank, i, j) for (i, j), rank in open_.items()):
        if rank[2] < 3 and i not in used and rows[j]["ext_key"] not in unsure:
            used.add(i)
            unsure[rows[j]["ext_key"]] = olds[i]
    return certain, unsure


def _by_key(existing: Mapping[str, Dict[str, Any]], pending: Sequence[Dict[str, Any]],
            rows: Sequence[Dict[str, Any]]) -> set:
    """The keys of ``rows`` that do say which stored row it is. Of several pending charges that read the same
    (one hash, numbered), the number says nothing once one is gone or settled, or the times, the currency or
    the payments (not in the hash) differ; nor does the key of one that a settled row new in this pull fits as well."""
    stored = Counter(r["ext_key"].rpartition(":")[0] for r in pending)
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        old = existing.get(row["ext_key"])
        if row["twins"] in stored and (old is None or old["status"] == "pending"):
            groups.setdefault(row["twins"], []).append(row)
    doubtful = {base for base, group in groups.items()
                if len(group) < stored[base] or len({r["status"] for r in group}) > 1
                or any(_moments_apart(existing[r["ext_key"]], r)
                       or any(existing[r["ext_key"]][k] != r[k] for k in ("orig_amount", "orig_currency", "installment_total"))
                       for r in group if r["ext_key"] in existing)}
    settled = [r for r in rows if r["status"] == "completed" and r["ext_key"] not in existing]
    for old in pending if settled else ():
        row = next((r for r in groups.get(old["ext_key"].rpartition(":")[0], ()) if r["ext_key"] == old["ext_key"]), None)
        if row and any(rank[2] <= (2 if _moments_apart(old, row) is None else 0)
                       for rank in (_settles(old, r) for r in settled) if rank):
            doubtful.add(row["twins"])
    return {r["ext_key"] for r in rows if r["ext_key"] in existing
            and (existing[r["ext_key"]]["status"] != "pending" or r["twins"] not in doubtful)}


def _number_by_time(conn, user: User, account_id: str, rows: Sequence[Dict[str, Any]]) -> None:
    """Settled rows that read the same but have exact times keep the number of the stored row of their time,
    whatever the order of the pull and whichever of them it leaves out; one of another time gets a new number."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        if row["twins"]:
            groups.setdefault(row["twins"], []).append(row)
    for base, group in groups.items():
        if any(r["status"] != "completed" or not r["occurred_at"] for r in group):
            continue
        olds = conn.execute("SELECT ext_key, status, occurred_at FROM money_transactions WHERE account_id = ? "
                            "AND user_id = ? AND ext_key > ? AND ext_key < ? ORDER BY ext_key",
                            (account_id, user.id, f"{base}:", f"{base};")).fetchall()  # ';' follows ':'
        if any(r["status"] != "completed" or not r["occurred_at"] for r in olds):
            continue
        left = {old["ext_key"]: old for old in olds}
        taken = set(left)
        free = iter([k for n in range(len(olds) + len(group)) if (k := f"{base}:{n}") not in taken])
        for row in group:
            key = next((k for k, old in left.items() if _moments_apart(old, row) == 0), None)
            left.pop(key, None)
            row["ext_key"] = key or next(free)


def _from_files(conn, user: User, account_id: str, rows: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """The rows a statement file brought before the sync did, by the ``ext_key`` of the one of ``rows`` each is."""
    if not rows:
        return {}
    files: Dict[Tuple[str, int, str], List[Dict[str, Any]]] = {}
    for r in conn.execute("SELECT * FROM money_transactions WHERE account_id = ? AND user_id = ? "
                          "AND source = 'scrape' AND ext_key LIKE 'file:%' ORDER BY ext_key", (account_id, user.id)):
        files.setdefault(fingerprint(r["purchase_date"], r["amount"], r["description"] or ""), []).append(dict(r))
    found = {}
    for row in rows:
        same = files.get(fingerprint(row["purchase_date"], row["amount"], row["description"]))
        if same:
            found[row["ext_key"]] = same.pop(0)
    return found


def _absorb(conn, user: User, old: Dict[str, Any], twin: Mapping[str, Any]) -> None:
    """Fold a statement file's row ``twin`` into the pending row ``old`` of the same purchase, found only now that
    it settled at the file's amount (foreign, or in payments): what the user said of either stays."""
    said = {k: twin[k] for k in ("one_off", "yearly") if old[k] is None and twin[k] is not None}
    if twin["note"] and twin["note"] != old["note"]:
        said["note"] = f"{old['note']} · {twin['note']}" if old["note"] else twin["note"]
    if twin["category_source"] == "user" and old["category_source"] != "user":
        said.update({k: twin[k] for k in ("category", "category_source", "flow")})
    for k, value in said.items():
        conn.execute(f"UPDATE money_transactions SET {k} = ? WHERE id = ? AND user_id = ?", (value, old["id"], user.id))
    old.update(said)
    conn.execute("UPDATE OR IGNORE money_marks SET ref = ? WHERE user_id = ? AND scope = 'charge' AND ref = ?",
                 (old["id"], user.id, twin["id"]))
    conn.execute("DELETE FROM money_transactions WHERE id = ? AND user_id = ?", (twin["id"], user.id))


def _rekey(conn, user: User, old: Mapping[str, Any], row: Mapping[str, Any], rules: Mapping[str, Dict[str, Any]],
           now: str) -> bool:
    """Make the stored row ``old`` the pull's ``row``: its key and scraped fields, the same id, and what the
    user and the classification said of it. A name nobody gave yet, and another merchant's rule, follow the row.
    False when ``old`` is not there any more."""
    changes = {**_changes(old, row), "ext_key": row["ext_key"], "raw": row["raw"], "updated_at": now}
    rule = _rule(row, rules)
    if (old.get("merchant") or "") == (old.get("description") or ""):
        changes["merchant"] = _name(row, rule)
    if rule and old.get("merchant_key") != row["merchant_key"] and old.get("category_source") != "user":
        if rule.get("category"):
            changes.update(category=rule["category"], category_source="rule")
        changes.update({k: rule[k] for k in ("merchant", "flow") if rule.get(k)})
    return conn.execute(f"UPDATE money_transactions SET {', '.join(f'{k} = ?' for k in changes)} "
                        "WHERE id = ? AND user_id = ?", (*changes.values(), old["id"], user.id)).rowcount == 1


def _told_as(user: User, old: Mapping[str, Any], row: Mapping[str, Any]) -> str:
    """``changed``; ``new`` for a pending foreign purchase whose amount in the user's currency came only now
    (``event_types.announce`` left it out until then)."""
    return "new" if store.unconverted(user, old) and not store.unconverted(user, row) else "changed"


def _store_rows(conn, user: User, account_id: str, rows: Sequence[Dict[str, Any]], rules: Mapping[str, Dict[str, Any]],
                now: str, out: Dict[str, List[str]]) -> None:
    _number_by_time(conn, user, account_id, rows)
    keys = [r["ext_key"] for r in rows]
    existing: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        existing.update((r["ext_key"], dict(r)) for r in conn.execute(
            f"SELECT * FROM money_transactions WHERE account_id = ? AND user_id = ? "
            f"AND ext_key IN ({','.join('?' * len(chunk))})", (account_id, user.id, *chunk)))
    pending = [dict(r) for r in conn.execute(
        "SELECT * FROM money_transactions WHERE account_id = ? AND user_id = ? AND source = 'scrape' "
        "AND status = 'pending' ORDER BY ext_key", (account_id, user.id))]
    told = _by_key(existing, pending, rows)
    vanished = [r for r in pending if r["ext_key"] not in told]
    unknown = [r for r in rows if r["ext_key"] not in told]
    known, unsure = _pair(vanished, unknown)
    # A row a key does not tell is moved or deleted below: nothing may be looked up by its old key.
    existing = {k: old for k, old in existing.items() if k in told}
    was = {**existing, **known}
    resettled = [r for r in rows if r["ext_key"] in was and was[r["ext_key"]]["status"] == "pending"
                 and was[r["ext_key"]]["amount"] != r["amount"]]
    from_files = _from_files(conn, user, account_id, [r for r in unknown if r["ext_key"] not in known] + resettled)
    for key, twin in from_files.items():
        if key in was:
            _absorb(conn, user, was[key], twin)
        else:
            known[key] = twin
    kept = {old["id"] for old in known.values()}
    conn.executemany("DELETE FROM money_transactions WHERE id = ? AND user_id = ?",
                     [(r["id"], user.id) for r in vanished if r["id"] not in kept])
    # Two of them may trade keys: out of the way first.
    conn.executemany("UPDATE money_transactions SET ext_key = 'moving:' || id WHERE id = ? AND user_id = ?",
                     [(i, user.id) for i in kept])
    unsaid = sum(1 for r in vanished if r["id"] not in kept and r["note"])
    if unsaid:
        logger.warning(f"Money ingest: {unsaid} pending row(s) with a note of account {account_id} are gone, or "
                       "settled as one of several alike")
    for row in rows:
        key = row["ext_key"]
        if key in unsure and key not in known:  # the account had it: stored afresh, nothing said of it, no news
            out[_told_as(user, unsure[key], row)].append(insert_row(conn, user, account_id, row, rules, now))
            continue
        old = known.get(key) or existing.get(key)
        if old is None:
            there = False
        elif key in known:
            there = _rekey(conn, user, old, row, rules, now)
        else:
            changes = _changes(old, row)
            if not changes and old["raw"] == row["raw"]:
                continue
            values = {**changes, "raw": row["raw"], "updated_at": now if changes else old["updated_at"]}
            there = conn.execute(f"UPDATE money_transactions SET {', '.join(f'{k} = ?' for k in values)} "
                                 "WHERE id = ? AND user_id = ?", (*values.values(), old["id"], user.id)).rowcount == 1
            if there and not changes:
                continue
        if there:
            out[_told_as(user, old, row)].append(old["id"])
        else:  # a charge the site reports is always stored
            out["new"].append(insert_row(conn, user, account_id, row, rules, now))
