import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from Crypto.Hash import HMAC, SHA256

import crypto_service as cs

KEY = bytes(range(32))
T0 = 1_800_000_000


def payload(**ubah):
    p = {
        "voucher_id": "a" * 32,
        "nominal_liter": 20,
        "issued_at": T0,
        "expiry_at": T0 + 86400,
        "issuer": cs.ISSUER,
    }
    p.update(ubah)
    return p


def tanda_tangani(raw: bytes, key=KEY) -> str:
    """Membuat token dari byte mentah apa pun (untuk menguji tahap 3)."""
    return cs.b64url_encode(raw) + "." + HMAC.new(key, raw, SHA256).hexdigest()


def ganti_char(teks: str, idx: int) -> str:
    c = teks[idx]
    return teks[:idx] + ("0" if c != "0" else "1") + teks[idx + 1:]


# ---------- normal ----------
def test_bolak_balik_valid():
    token, fp = cs.make_token(payload(), KEY)
    kode, p = cs.verify_token(token, KEY)
    assert kode == cs.OK and p == payload()
    assert fp == cs.fingerprint(token)


def test_kunci_dan_id_acak():
    assert len(cs.generate_key()) == 32 and cs.generate_key() != cs.generate_key()
    a, b = cs.new_voucher_id(), cs.new_voucher_id()
    assert len(a) == 32 and a != b and int(a, 16) >= 0


def test_kanonisasi_tidak_bergantung_urutan_kunci():
    p = payload()
    terbalik = dict(reversed(list(p.items())))
    assert cs.canonicalize(p) == cs.canonicalize(terbalik)
    assert cs.make_token(p, KEY)[0] == cs.make_token(terbalik, KEY)[0]


def test_sidik_jari_bukan_token_dan_stabil():
    token, fp = cs.make_token(payload(), KEY)
    assert fp != token and len(fp) == 64 and fp == cs.fingerprint(token + "  ")


# ---------- negatif: HMAC ----------
def test_nominal_diubah_hmac_gagal():
    token, _ = cs.make_token(payload(), KEY)
    b64, tag = token.split(".")
    p = json.loads(cs.b64url_decode(b64))
    p["nominal_liter"] = 1000
    palsu = cs.b64url_encode(cs.canonicalize(p)) + "." + tag
    assert cs.verify_token(palsu, KEY) == (cs.HMAC_FAIL, None)


def test_tag_diubah_satu_karakter():
    token, _ = cs.make_token(payload(), KEY)
    assert cs.verify_token(ganti_char(token, len(token) - 1), KEY)[0] == cs.HMAC_FAIL


def test_kunci_berbeda_ditolak():
    token, _ = cs.make_token(payload(), KEY)
    assert cs.verify_token(token, cs.generate_key())[0] == cs.HMAC_FAIL


# ---------- negatif: struktur ----------
@pytest.mark.parametrize("token", [
    "", "abc", "a.b.c", ".abc", "abc.",
    "isi." + "0" * 63, "isi." + "G" * 64, "isi." + "A" * 64, "isi!.%s" % ("0" * 64),
    None, 123, b"bytes",
])
def test_struktur_rusak(token):
    assert cs.verify_token(token, KEY) == (cs.MALFORMED, None)


def test_penyandian_tidak_kanonis_ditolak():
    token, _ = cs.make_token(payload(), KEY)
    b64, tag = token.split(".")
    assert cs.verify_token(b64 + "=." + tag, KEY)[0] == cs.MALFORMED


# ---------- negatif: skema (MAC valid, isi salah) ----------
@pytest.mark.parametrize("p", [
    payload(nominal_liter=0), payload(nominal_liter=1001), payload(nominal_liter=20.0),
    payload(nominal_liter=True), payload(issuer="Penerbit Lain"),
    payload(voucher_id="xyz"), payload(expiry_at=T0), payload(issued_at=0),
    {**payload(), "tambahan": 1},
    {k: v for k, v in payload().items() if k != "issuer"},
])
def test_skema_salah_walau_mac_valid(p):
    token = tanda_tangani(json.dumps(p, sort_keys=True, separators=(",", ":")).encode())
    assert cs.verify_token(token, KEY) == (cs.PAYLOAD_FAIL, None)


def test_json_tidak_kanonis_ditolak():
    raw = json.dumps(payload(), indent=2).encode()  # ada spasi, bukan bentuk kanonis
    assert cs.verify_token(tanda_tangani(raw), KEY)[0] == cs.PAYLOAD_FAIL


@pytest.mark.parametrize("raw", [b"bukan json", b"\xff\xfe", b"[1,2]", b"null"])
def test_isi_bukan_objek_json(raw):
    assert cs.verify_token(tanda_tangani(raw), KEY)[0] == cs.PAYLOAD_FAIL


def test_make_token_menolak_payload_tidak_sah():
    with pytest.raises(ValueError):
        cs.make_token(payload(nominal_liter=0), KEY)
