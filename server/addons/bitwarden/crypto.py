"""Bitwarden's encryption, as much as reading a vault takes (docs/bitwarden.md, "The vault's keys").

The master password and the email make the **master key** (PBKDF2 or Argon2id), whose hash signs in and which
opens the **user key**; the user key opens the items, the private key and through it the organizations' keys;
an item may have a key of its own. Pure: no network, nothing kept."""

import base64
import hashlib
import hmac
from dataclasses import dataclass
from typing import Any, Mapping, Optional
from urllib.parse import parse_qs, unquote, urlparse

from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

PBKDF2, ARGON2ID = 0, 1
# What a server may ask of the key derivation: below, a hostile server could weaken it; above, stall Dana.
_PBKDF2_ROUNDS = (5_000, 2_000_000)
_ARGON_ROUNDS, _ARGON_MIB, _ARGON_LANES = (2, 10), (15, 1024), (1, 16)


class CryptoError(ValueError):
    """Something that cannot be opened with the key at hand (never says what was in it)."""


@dataclass(frozen=True)
class Key:
    """A symmetric key: AES-256-CBC with HMAC-SHA256."""
    enc: bytes
    mac: bytes

    @classmethod
    def of(cls, raw: bytes) -> "Key":
        if len(raw) != 64:
            raise CryptoError("This vault uses a kind of key Dana cannot read yet.")
        return cls(raw[:32], raw[32:])

    @property
    def raw(self) -> bytes:
        return self.enc + self.mac


def _within(value: int, limits: Any, what: str) -> int:
    if not limits[0] <= value <= limits[1]:
        raise CryptoError(f"The server asked for an unusual key derivation ({what}).")
    return value


def master_key(password: str, email: str, kdf: Mapping[str, Any]) -> bytes:
    """The 32-byte master key. ``kdf``: ``{kind, rounds, memory, lanes}`` as the server's prelogin says."""
    secret, salt = password.encode(), email.strip().lower().encode()
    rounds = int(kdf.get("rounds") or 0)
    if kdf.get("kind") == ARGON2ID:
        return Argon2id(salt=hashlib.sha256(salt).digest(), length=32, iterations=_within(rounds, _ARGON_ROUNDS, "rounds"),
                        lanes=_within(int(kdf.get("lanes") or 0), _ARGON_LANES, "lanes"),
                        memory_cost=_within(int(kdf.get("memory") or 0), _ARGON_MIB, "memory") * 1024).derive(secret)
    if kdf.get("kind") != PBKDF2:
        raise CryptoError("The server asked for a key derivation Dana does not know.")
    return hashlib.pbkdf2_hmac("sha256", secret, salt, _within(rounds, _PBKDF2_ROUNDS, "rounds"), 32)


def password_hash(master: bytes, password: str) -> str:
    """What proves the master password to the server (base64)."""
    return base64.b64encode(hashlib.pbkdf2_hmac("sha256", master, password.encode(), 1, 32)).decode()


def stretch(master: bytes) -> Key:
    def part(info: bytes) -> bytes:
        return HKDFExpand(algorithm=hashes.SHA256(), length=32, info=info).derive(master)
    return Key(part(b"enc"), part(b"mac"))


def decrypt(value: str, key: Key) -> bytes:
    """One encrypted string (``2.<iv>|<text>|<mac>``)."""
    kind, _, rest = str(value or "").partition(".")
    parts = rest.split("|")
    if kind != "2" or len(parts) != 3:
        raise CryptoError("This vault has an item encrypted in a way Dana cannot read yet.")
    try:
        iv, data, mac = (base64.b64decode(p, validate=True) for p in parts)
    except ValueError as e:
        raise CryptoError("Not an encrypted value.") from e
    if not hmac.compare_digest(mac, hmac.new(key.mac, iv + data, hashlib.sha256).digest()):
        raise CryptoError("The key does not open this.")
    try:
        opener = Cipher(algorithms.AES(key.enc), modes.CBC(iv)).decryptor()
        unpad = padding.PKCS7(128).unpadder()
        return unpad.update(opener.update(data) + opener.finalize()) + unpad.finalize()
    except ValueError as e:
        raise CryptoError("The key does not open this.") from e


def text(value: Optional[str], key: Key) -> str:
    """A decrypted text ("" for none)."""
    return decrypt(value, key).decode("utf-8", "replace") if value else ""


def decrypt_rsa(value: str, private_der: bytes) -> bytes:
    """An organization's key, encrypted to the user's public key (``4.<data>``: RSA-2048, OAEP with SHA-1)."""
    kind, _, rest = str(value or "").partition(".")
    if kind != "4":
        raise CryptoError("This organization's key is encrypted in a way Dana cannot read yet.")
    try:
        private = serialization.load_der_private_key(private_der, password=None)
        return private.decrypt(base64.b64decode(rest.split("|")[0]), rsa_padding.OAEP(  # type: ignore[union-attr,call-arg]
            mgf=rsa_padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None))
    except ValueError as e:
        raise CryptoError("The organization's key does not open.") from e


# --- One-time codes -------------------------------------------------------------------------------

_STEAM = "23456789BCDFGHJKMNPQRTVWXY"


def one_time_code(secret: str, now: float) -> str:
    """The code of an item's authenticator key now: a base32 key, an ``otpauth://totp/`` address or ``steam://``."""
    digits, period, algorithm, steam = 6, 30, "sha1", False
    raw = secret.strip()
    if raw.lower().startswith("otpauth://"):
        given = {k.lower(): v[0] for k, v in parse_qs(urlparse(raw).query).items()}
        raw, algorithm = given.get("secret", ""), given.get("algorithm", "sha1").lower()
        try:
            digits, period = int(given.get("digits", 6)), int(given.get("period", 30))
        except ValueError as e:
            raise CryptoError("The authenticator key is not one Dana can read.") from e
    elif raw.lower().startswith("steam://"):
        raw, steam = unquote(raw[8:]), True
    clean = "".join(raw.split()).replace("-", "").rstrip("=").upper()
    if algorithm not in ("sha1", "sha256", "sha512") or not 1 <= digits <= 10 or period < 1 or not clean:
        raise CryptoError("The authenticator key is not one Dana can read.")
    try:
        key = base64.b32decode(clean + "=" * (-len(clean) % 8))
    except ValueError as e:
        raise CryptoError("The authenticator key is not one Dana can read.") from e
    mac = hmac.new(key, int(now // period).to_bytes(8, "big"), algorithm).digest()
    at = mac[-1] & 15
    number = int.from_bytes(mac[at:at + 4], "big") & 0x7FFFFFFF
    if steam:
        out = ""
        for _ in range(5):
            number, i = divmod(number, len(_STEAM))
            out += _STEAM[i]
        return out
    return str(number % 10 ** digits).zfill(digits)
