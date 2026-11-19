import os
import sqlite3
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import crypto_service as cs
import database as db

KEY = bytes(range(32))
T0 = 1_800_000_000


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "uji.db"
    db.init_db(p)
    return p


def terbit(path, nominal=20, issued=T0, durasi=86400):
    """Menerbitkan voucher lewat fungsi asli. Mengembalikan (payload, token, sidik)."""
    p = {"voucher_id": cs.new_voucher_id(), "nominal_liter": nominal,
         "issued_at": issued, "expiry_at": issued + durasi, "issuer": cs.ISSUER}
    token, fp = cs.make_token(p, KEY)
    db.issue_voucher(path, p, fp, now=issued)
    return p, token, fp


def aksi(path):
    return [l["action"] for l in reversed(db.list_logs(path))]


# ---------- skenario wajib ----------
def test_voucher_valid_ditebus_sekali(path):
    p, _, fp = terbit(path)
    assert db.redeem(path, p["voucher_id"], fp, "Budi", now=T0 + 10) == "REDEEM_SUCCESS"
    v = db.get_voucher(path, p["voucher_id"])
    assert v["status"] == "redeemed" and v["redeemed_by"] == "Budi" and v["redeemed_at"] == T0 + 10


def test_penebusan_ganda_ditolak(path):
    p, _, fp = terbit(path)
    assert db.redeem(path, p["voucher_id"], fp, "A", now=T0 + 1) == "REDEEM_SUCCESS"
    assert db.redeem(path, p["voucher_id"], fp, "B", now=T0 + 2) == "REDEEM_FAIL_DOUBLE_SPEND"
    assert aksi(path) == ["ISSUE", "REDEEM_SUCCESS", "REDEEM_FAIL_DOUBLE_SPEND"]


def test_balapan_20_thread_hanya_satu_berhasil(path):
    p, _, fp = terbit(path)
    hasil, pagar = [], threading.Barrier(20)

    def kerja(i):
        pagar.wait()
        hasil.append(db.redeem(path, p["voucher_id"], fp, f"petugas{i}", now=T0 + 5))

    thread = [threading.Thread(target=kerja, args=(i,)) for i in range(20)]
    [t.start() for t in thread]
    [t.join() for t in thread]
    assert hasil.count("REDEEM_SUCCESS") == 1
    assert hasil.count("REDEEM_FAIL_DOUBLE_SPEND") == 19
    assert aksi(path).count("REDEEM_SUCCESS") == 1


# ---------- kedaluwarsa ----------
def test_kedaluwarsa_ditolak_dan_disinkronkan(path):
    p, _, fp = terbit(path, durasi=100)
    assert db.redeem(path, p["voucher_id"], fp, "A", now=T0 + 100) == "REDEEM_FAIL_EXPIRED"  # tepat di batas
    assert db.get_voucher(path, p["voucher_id"])["status"] == "expired"
    assert aksi(path) == ["ISSUE", "EXPIRE", "REDEEM_FAIL_EXPIRED"]
    assert db.list_logs(path, "EXPIRE")[0]["actor"] == "sistem"


def test_kedaluwarsa_aman_walau_status_belum_disinkronkan(path):
    p, _, fp = terbit(path, durasi=100)
    assert db.get_voucher(path, p["voucher_id"])["status"] == "issued"
    assert db.redeem(path, p["voucher_id"], fp, "A", now=T0 + 500) == "REDEEM_FAIL_EXPIRED"


def test_sync_expired_hanya_menyentuh_issued(path):
    a, _, fa = terbit(path, durasi=100)   # akan kedaluwarsa
    b, _, fb = terbit(path, durasi=100)   # ditebus dulu
    c, _, fc = terbit(path, durasi=100)   # dibatalkan dulu
    d, _, fd = terbit(path, durasi=9999)  # masih berlaku
    db.redeem(path, b["voucher_id"], fb, "A", now=T0 + 10)
    db.revoke_voucher(path, c["voucher_id"], now=T0 + 10)
    assert db.sync_expired(path, now=T0 + 200) == 1
    assert db.sync_expired(path, now=T0 + 200) == 0  # idempoten
    status = {x["voucher_id"]: x["status"] for x in db.list_vouchers(path)}
    assert status[a["voucher_id"]] == "expired" and status[b["voucher_id"]] == "redeemed"
    assert status[c["voucher_id"]] == "revoked" and status[d["voucher_id"]] == "issued"


# ---------- revoke ----------
def test_revoke_lalu_tebus_ditolak(path):
    p, _, fp = terbit(path)
    assert db.revoke_voucher(path, p["voucher_id"], now=T0 + 1) == (True, "")
    assert db.redeem(path, p["voucher_id"], fp, "A", now=T0 + 2) == "REDEEM_FAIL_REVOKED"


def test_revoke_ditolak_bila_sudah_ditebus_atau_kedaluwarsa_atau_tidak_ada(path):
    a, _, fa = terbit(path)
    db.redeem(path, a["voucher_id"], fa, "A", now=T0 + 1)
    assert db.revoke_voucher(path, a["voucher_id"], now=T0 + 2)[0] is False
    b, _, _ = terbit(path, durasi=100)
    assert db.revoke_voucher(path, b["voucher_id"], now=T0 + 500) == (False, "voucher sudah kedaluwarsa")
    assert db.revoke_voucher(path, "f" * 32, now=T0)[0] is False
    assert db.get_voucher(path, b["voucher_id"])["status"] == "issued"


# ---------- tidak ditemukan, log, integritas ----------
def test_tidak_ditemukan_mencatat_voucher_id(path):
    assert db.redeem(path, "e" * 32, "f" * 64, "A", now=T0) == "REDEEM_FAIL_NOT_FOUND"
    log = db.list_logs(path)[0]
    assert log["action"] == "REDEEM_FAIL_NOT_FOUND" and log["voucher_id"] == "e" * 32


def test_log_kejadian_tanpa_voucher_id(path):
    db.log_event(path, "petugas", "REDEEM_FAIL_HMAC", None, "a" * 64, "petugas: A", now=T0)
    assert db.list_logs(path, "REDEEM_FAIL_HMAC")[0]["voucher_id"] is None


def test_sidik_jari_unik_dan_rollback(path):
    p, _, fp = terbit(path)
    q = dict(p, voucher_id=cs.new_voucher_id())
    with pytest.raises(sqlite3.IntegrityError):
        db.issue_voucher(path, q, fp, now=T0)  # sidik jari sama
    assert db.get_voucher(path, q["voucher_id"]) is None
    assert aksi(path) == ["ISSUE"]  # log tidak bocor dari transaksi yang gagal


def test_database_tidak_menyimpan_token_utuh(path):
    p, token, _ = terbit(path)
    with sqlite3.connect(str(path)) as conn:
        semua = " ".join(str(c) for t in ("vouchers", "transaction_logs")
                         for r in conn.execute(f"SELECT * FROM {t}") for c in r)
    assert token not in semua and token.split(".")[1] not in semua


def test_sibuk_bila_kunci_tulis_tidak_didapat(path):
    p, _, fp = terbit(path)
    penahan = sqlite3.connect(str(path), isolation_level=None)
    penahan.execute("BEGIN IMMEDIATE")  # menahan kunci tulis
    try:
        assert db.redeem(path, p["voucher_id"], fp, "A", now=T0 + 1, timeout=0.2) == "REDEEM_FAIL_BUSY"
    finally:
        penahan.execute("ROLLBACK")
        penahan.close()
    assert db.redeem(path, p["voucher_id"], fp, "A", now=T0 + 2) == "REDEEM_SUCCESS"