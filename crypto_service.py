"""Modul kriptografi voucher: murni, tanpa akses file atau basis data.

Token  : base64url(payload kanonis) + "." + hex(HMAC-SHA256(kunci, payload kanonis))
Sidik  : SHA-256(token), hanya sidik ini yang disimpan atau dicatat.
"""
import base64
import json
import re

from Crypto.Hash import HMAC, SHA256
from Crypto.Random import get_random_bytes

ISSUER = "Depot Air K9"
NOMINAL_MIN, NOMINAL_MAX = 1, 1000

# Skema payload: tepat 5 bidang dengan tipe ketat.
FIELDS = {
    "voucher_id": str,
    "nominal_liter": int,
    "issued_at": int,
    "expiry_at": int,
    "issuer": str,
}

_B64URL = re.compile(r"^[A-Za-z0-9_-]+$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^[0-9a-f]{32}$")

OK, MALFORMED, HMAC_FAIL, PAYLOAD_FAIL = "OK", "MALFORMED", "HMAC", "PAYLOAD"


def generate_key() -> bytes:
    """Kunci HMAC 32 byte dari sumber acak kriptografis."""
    return get_random_bytes(32)


def new_voucher_id() -> str:
    """ID voucher 128 bit acak, 32 karakter heksadesimal."""
    return get_random_bytes(16).hex()


def canonicalize(payload: dict) -> bytes:
    """JSON deterministik: kunci diurutkan, tanpa spasi, UTF-8."""
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sha256_hex(text: str) -> str:
    return SHA256.new(text.encode("utf-8")).hexdigest()


def fingerprint(token: str) -> str:
    """Sidik jari token (SHA-256), aman untuk disimpan dan dicatat."""
    return sha256_hex(token.strip())


def validate_schema(payload) -> bool:
    """Tahap 3: bentuk dan nilai payload harus tepat sesuai skema."""
    if not isinstance(payload, dict) or set(payload) != set(FIELDS):
        return False
    for name, tipe in FIELDS.items():
        if type(payload[name]) is not tipe:  # menolak bool dan float
            return False
    if not _ID.match(payload["voucher_id"]) or payload["issuer"] != ISSUER:
        return False
    if not NOMINAL_MIN <= payload["nominal_liter"] <= NOMINAL_MAX:
        return False
    if payload["issued_at"] <= 0 or payload["expiry_at"] <= payload["issued_at"]:
        return False
    return True


def make_token(payload: dict, key: bytes):
    """Membuat token dari payload. Mengembalikan (token, sidik_jari)."""
    if not validate_schema(payload):
        raise ValueError("payload tidak sesuai skema")
    raw = canonicalize(payload)
    tag = HMAC.new(key, raw, SHA256).hexdigest()
    token = b64url_encode(raw) + "." + tag
    return token, fingerprint(token)


def verify_token(token, key: bytes):
    """Verifikasi 3 tahap. Mengembalikan (kode, payload atau None).

    Kode: OK, MALFORMED (struktur), HMAC (tanda tangan), PAYLOAD (skema).
    """
    # Tahap 1: struktur
    if not isinstance(token, str):
        return MALFORMED, None
    parts = token.strip().split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return MALFORMED, None
    b64, tag = parts
    if not _B64URL.match(b64) or not _HEX64.match(tag):
        return MALFORMED, None
    try:
        raw = b64url_decode(b64)
    except ValueError:
        return MALFORMED, None
    if b64url_encode(raw) != b64:  # menolak penyandian yang tidak kanonis
        return MALFORMED, None

    # Tahap 2: HMAC, dibandingkan dalam waktu konstan oleh hexverify
    try:
        HMAC.new(key, raw, SHA256).hexverify(tag)
    except ValueError:
        return HMAC_FAIL, None

    # Tahap 3: skema, hanya dicek setelah MAC valid
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return PAYLOAD_FAIL, None
    if not validate_schema(payload) or canonicalize(payload) != raw:
        return PAYLOAD_FAIL, None
    return OK, payload
