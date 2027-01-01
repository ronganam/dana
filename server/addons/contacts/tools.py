"""Google Contacts tools: search and read the user's own copy of their
contacts; add or change a contact in Google only after the user approved
(``confirm``), then store what Google returned (addons/contacts/store.py)."""

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from addons.contacts import client, enrich, store
from addons.contacts.addon import addon
from core.addons import Approval, Connection, isolate
from core.text import norm_phone, shown_phone, valid_birthday
from core.users import User

logger = logging.getLogger(__name__)


def _phone_text(phone: Dict[str, Any]) -> str:
    shown = shown_phone(phone["number"]) if phone.get("number") else str(phone.get("value") or "")
    return shown + (f" ({phone['type']})" if phone.get("type") else "")


def _email_text(email: Dict[str, Any]) -> str:
    return str(email.get("value") or "") + (f" ({email['type']})" if email.get("type") else "")


def _line(contact: store.Contact) -> str:
    bits = [contact["name"] or "(no name)"]
    if contact["phones"]:
        bits.append(", ".join(_phone_text(p) for p in contact["phones"]))
    if contact["emails"]:
        bits.append(", ".join(str(e["value"]) for e in contact["emails"]))
    if contact["organisation"] and contact["organisation"] != contact["name"]:
        bits.append(contact["organisation"])
    if contact["birthday"]:
        bits.append(f"birthday {contact['birthday']}")
    return f"- [{contact['id']}] " + " · ".join(bits)


def _full(contact: store.Contact) -> str:
    out = [f"{contact['name'] or '(no name)'} [{contact['id']}]"]
    if contact["other_names"]:
        out.append("Also known as: " + ", ".join(contact["other_names"]))
    if contact["phones"]:
        out.append("Phones: " + ", ".join(_phone_text(p) for p in contact["phones"]))
    if contact["emails"]:
        out.append("Emails: " + ", ".join(_email_text(e) for e in contact["emails"]))
    if contact["birthday"]:
        out.append(f"Birthday: {contact['birthday']}")
    work = " — ".join(x for x in (contact["organisation"], contact["job_title"]) if x)
    if work:
        out.append(f"Organisation: {work}")
    return "\n".join(out)


def _not_read_yet(conn: Connection) -> Optional[str]:
    if store.synced_at(conn.user) is None:
        return "The contacts have not been read from Google yet; try again in a minute."
    return None


def _resolve(user: User, ref: Any) -> Tuple[Optional[store.Contact], List[store.Contact]]:
    """The contact ``ref`` names: its id, else a name / number / email only one
    contact matches. Returns (the contact, or None with the candidates)."""
    text = str(ref or "").strip()
    contact = store.get(user, text)
    if contact is not None or not text or re.fullmatch(r"people/\S*|c\d+", text):
        return contact, []
    found = store.search(user, text, 6)
    return (found[0], []) if len(found) == 1 else (None, found)


def _unresolved(conn: Connection, ref: Any, candidates: List[store.Contact]) -> str:
    if candidates:
        return (f"Error: several contacts match '{ref}'; ask which one, then pass its id:\n"
                + "\n".join(_line(c) for c in candidates))
    return _not_read_yet(conn) or f"Error: no contact '{ref}'. Find it with search_contacts."


@addon.tool()
def search_contacts(conn: Connection, query: str, limit: int = 10) -> str:
    """Search the user's Google Contacts by name (any language or script, partial is fine), phone number or email: use it for someone's number or email instead of asking the user.

    Args:
        query: A name or part of it, a phone number or an email address.
        limit: The maximum number of contacts to return (default 10, at most 50).
    """
    found = store.search(conn.user, query, limit)
    if not found:
        return _not_read_yet(conn) or f"No contacts matching '{query}'."
    return "\n".join(_line(c) for c in found)


@addon.tool()
def get_contact(conn: Connection, contact_id: str) -> str:
    """Everything one Google contact has, also its other names and job title (search_contacts shows the rest).

    Args:
        contact_id: The contact's id from search_contacts (e.g. 'people/c123'), or a name only one contact has.
    """
    contact, candidates = _resolve(conn.user, contact_id)
    return _full(contact) if contact is not None else _unresolved(conn, contact_id, candidates)


def _name_field(name: str) -> List[Dict[str, Any]]:
    return [{"unstructuredName": name}]


def _birthday_field(birthday: str) -> List[Dict[str, Any]]:
    """``YYYY-MM-DD`` / ``MM-DD`` as the People API's birthdays ('' removes it; ValueError when invalid)."""
    value = valid_birthday(birthday)
    if not value:
        return []
    parts = [int(x) for x in value.split("-")]
    date = {"year": parts[0], "month": parts[1], "day": parts[2]} if len(parts) == 3 else \
        {"month": parts[0], "day": parts[1]}
    return [{"date": date}]


def _organisation_field(name: str, title: str) -> List[Dict[str, Any]]:
    entry = {k: v for k, v in (("name", name), ("title", title)) if v}
    return [entry] if entry else []


def _organisations(person: Dict[str, Any], name: str) -> List[Dict[str, Any]]:
    """Google's ``person``'s organisations with the one the copy shows (the first with a name or a title:
    ``store.parse``) called ``name`` ('' removes its name, and it when it has no title); the others as they are."""
    out = [{k: v for k, v in org.items() if k not in ("metadata", "formattedType")} for org in person.get("organizations") or []]
    shown = next((org for org in out if org.get("name") or org.get("title")), None)
    if shown is None:
        return out + _organisation_field(name, "")
    shown.pop("name", None)
    if name:
        shown["name"] = name
    return [org for org in out if org is not shown or name or org.get("title")]


def _write(conn: Connection, contact: store.Contact, fields: Dict[str, Any], organisation: str) -> Dict[str, Any]:
    """Send ``fields`` to Google (blocking). It replaces the organisations as a whole and the copy has only the first,
    so they are read from there first; a contact changed there meanwhile is still refused by the stored etag."""
    if "organizations" in fields:
        fields = {**fields, "organizations": _organisations(client.get(conn, contact["id"]), organisation)}
    return client.update(conn, contact["id"], contact["etag"], fields)


def _typed(value: str, kind: str) -> Dict[str, Any]:
    return {"value": value, "type": kind} if kind else {"value": value}


def _changes(contact: store.Contact, *, name: Optional[str], add_phone: Optional[str], remove_phone: Optional[str],
             add_email: Optional[str], remove_email: Optional[str], birthday: Optional[str],
             organisation: Optional[str]) -> Dict[str, Any]:
    """The People API fields (each in full) that turn ``contact`` into what was asked.

    Raises:
        ValueError: a value that cannot be used (the message says which).
    """
    fields: Dict[str, Any] = {}
    if name is not None and name.strip() and name.strip() != contact["name"]:
        fields["names"] = _name_field(name.strip())
    if add_phone or remove_phone:
        phones = list(contact["phones"])
        if remove_phone:
            gone = norm_phone(remove_phone)
            kept = [p for p in phones if not ((gone and p.get("number") == gone) or p.get("value") == remove_phone)]
            if len(kept) == len(phones):
                raise ValueError(f"the contact has no number {remove_phone}")
            phones = kept
        if add_phone:
            if not any(ch.isdigit() for ch in add_phone):
                raise ValueError(f"{add_phone} is not a phone number")
            new = norm_phone(add_phone)
            if not any((new and p.get("number") == new) or p.get("value") == add_phone for p in phones):
                phones.append({"value": add_phone.strip(), "type": ""})
        if phones != contact["phones"]:
            fields["phoneNumbers"] = [_typed(p["value"], p.get("type") or "") for p in phones]
    if add_email or remove_email:
        emails = list(contact["emails"])
        if remove_email:
            kept = [e for e in emails if str(e["value"]).lower() != remove_email.strip().lower()]
            if len(kept) == len(emails):
                raise ValueError(f"the contact has no email {remove_email}")
            emails = kept
        if add_email:
            if "@" not in add_email:
                raise ValueError(f"{add_email} is not an email address")
            if not any(str(e["value"]).lower() == add_email.strip().lower() for e in emails):
                emails.append({"value": add_email.strip(), "type": ""})
        if emails != contact["emails"]:
            fields["emailAddresses"] = [_typed(e["value"], e.get("type") or "") for e in emails]
    if birthday is not None and valid_birthday(birthday) != contact["birthday"]:
        fields["birthdays"] = _birthday_field(birthday)
    if organisation is not None and organisation.strip() != contact["organisation"]:
        fields["organizations"] = _organisation_field(organisation.strip(), contact["job_title"])
    return fields


def _contact_name(user: Optional[User], contact_id: Any) -> str:
    try:
        contact = _resolve(user, contact_id)[0] if user is not None else None
        return (contact or {}).get("name") or ""
    except Exception:
        return ""


def _describe_update_contact(user: Optional[User], a: Dict[str, Any]) -> Approval:
    name = _contact_name(user, a.get("contact_id"))
    title = f"Change {isolate(name)} in Google Contacts" if name else "Change a Google contact"
    return Approval(title, "Change contact", "👤", title + "?", yes="Change", no="Leave it",
                    facts=[("Contact", "" if name else a.get("contact_id")), ("New name", a.get("name")),
                           ("Add number", a.get("add_phone")), ("Remove number", a.get("remove_phone")),
                           ("Add email", a.get("add_email")), ("Remove email", a.get("remove_email")),
                           ("Birthday", "remove" if a.get("birthday") == "" else a.get("birthday")),
                           ("Organisation", "remove" if a.get("organisation") == "" else a.get("organisation"))])


def _describe_add_contact(user: Optional[User], a: Dict[str, Any]) -> Approval:
    title = f"Add {isolate(a.get('name')) or 'a contact'} to Google Contacts"
    return Approval(title, "New contact", "👤", title + "?", yes="Add", no="Don't add",
                    facts=[("Phone", a.get("phone")), ("Email", a.get("email")), ("Birthday", a.get("birthday")),
                           ("Organisation", a.get("organisation"))])


@addon.tool(stores={"name": "google_contacts.name", "organisation": "google_contacts.organisation", "add_phone": "google_contacts.phones", "remove_phone": "", "add_email": "google_contacts.emails", "remove_email": "", "birthday": "google_contacts.birthday"}, is_write=True, confirm=True, describe=_describe_update_contact)
async def update_contact(conn: Connection, contact_id: str, name: Optional[str] = None,
                         add_phone: Optional[str] = None, remove_phone: Optional[str] = None,
                         add_email: Optional[str] = None, remove_email: Optional[str] = None,
                         birthday: Optional[str] = None, organisation: Optional[str] = None) -> str:
    """Change an existing contact in the user's Google Contacts (the user approves it first). Only the fields given change.

    Args:
        contact_id: The contact's id from search_contacts (e.g. 'people/c123'), or a name only one contact has.
        name: A new full name.
        add_phone: A phone number to add.
        remove_phone: One of the contact's phone numbers to remove.
        add_email: An email address to add.
        remove_email: One of the contact's email addresses to remove.
        birthday: YYYY-MM-DD, or MM-DD when the year is unknown; an empty string removes it.
        organisation: The company or organisation they belong to; an empty string removes it.
    """
    user = conn.user
    contact, candidates = _resolve(user, contact_id)
    if contact is None:
        return _unresolved(conn, contact_id, candidates)
    try:
        fields = _changes(contact, name=name, add_phone=add_phone, remove_phone=remove_phone, add_email=add_email,
                          remove_email=remove_email, birthday=birthday, organisation=organisation)
    except ValueError as e:
        return f"Error: {e}"
    if not fields:
        return f"Nothing to change: {contact['name'] or contact['id']} already has that."
    try:
        person = await asyncio.to_thread(_write, conn, contact, fields, (organisation or "").strip())
    except client.ContactChanged:
        # Someone changed it in Google since the last sync: read it again, change nothing.
        try:
            store.save(user, await asyncio.to_thread(client.get, conn, contact["id"]))
        except client.ContactGone:
            store.remove(user, contact["id"])
        except Exception as e:
            logger.warning(f"Reading a changed contact again failed: {client.failure_reason(conn, e)}")
        return ("Error: this contact was changed in Google Contacts since it was last read, so nothing was "
                "changed. It has been read again: look at it with get_contact and repeat the change if it is "
                "still needed.")
    except client.ContactGone:
        store.remove(user, contact["id"])
        return "Error: this contact no longer exists in Google Contacts."
    except Exception as e:
        logger.error(f"Updating a Google contact failed: {client.failure_reason(conn, e)}", exc_info=True)
        return f"Error: {client.failure_reason(conn, e)}"
    saved = store.save(user, person)
    enrich.fill_people(user)
    return f"Updated in Google Contacts:\n{_full(saved)}"


@addon.tool(stores={"name": "google_contacts.name", "organisation": "google_contacts.organisation", "phone": "google_contacts.phones", "email": "google_contacts.emails", "birthday": "google_contacts.birthday"}, is_write=True, confirm=True, describe=_describe_add_contact)
async def add_contact(conn: Connection, name: str, phone: Optional[str] = None, email: Optional[str] = None,
                      birthday: Optional[str] = None, organisation: Optional[str] = None) -> str:
    """Add a new contact to the user's Google Contacts (the user approves it first). Search first: change an existing contact with update_contact instead of adding a second one.

    Args:
        name: The contact's full name.
        phone: Their phone number.
        email: Their email address.
        birthday: YYYY-MM-DD, or MM-DD when the year is unknown.
        organisation: The company or organisation they belong to.
    """
    user = conn.user
    name = (name or "").strip()
    if not name:
        return "Error: a contact needs a name."
    fields: Dict[str, Any] = {"names": _name_field(name)}
    if phone:
        if not any(ch.isdigit() for ch in phone):
            return f"Error: {phone} is not a phone number."
        number = norm_phone(phone)
        holder = next((c for c in store.all_contacts(user) if number and number in store.numbers_of(c)), None)
        if holder is not None:
            return (f"Error: {holder['name'] or 'a contact'} [{holder['id']}] already has that number; "
                    "change that contact with update_contact.")
        fields["phoneNumbers"] = [{"value": phone.strip()}]
    if email:
        if "@" not in email:
            return f"Error: {email} is not an email address."
        fields["emailAddresses"] = [{"value": email.strip()}]
    try:
        if birthday:
            fields["birthdays"] = _birthday_field(birthday)
    except ValueError as e:
        return f"Error: {e}"
    if organisation and organisation.strip():
        fields["organizations"] = _organisation_field(organisation.strip(), "")
    try:
        person = await asyncio.to_thread(client.create, conn, fields)
    except Exception as e:
        logger.error(f"Adding a Google contact failed: {client.failure_reason(conn, e)}", exc_info=True)
        return f"Error: {client.failure_reason(conn, e)}"
    saved = store.save(user, person)
    enrich.fill_people(user)
    return f"Added to Google Contacts:\n{_full(saved)}"
