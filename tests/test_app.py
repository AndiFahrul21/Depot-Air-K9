import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import app as aplikasi
import config
import crypto_service as cs
import database as db


@pytest.fixture
def klien(tmp_path, monkeypatch):
    jalur = tmp_path / "app_uji.db"
    monkeypatch.setattr(config, "DATABASE_PATH", jalur)
    db.init_db(jalur)
    aplikasi.app.config["TESTING"] = True
    with aplikasi.app.test_client() as c:
        c.jalur = jalur
        yield c


def csrf(c):
    c.get("/masuk")
    with c.session_transaction() as s:
        return s["csrf"]


def masuk(c, password=None):
    return c.post("/masuk", data={
        "csrf_token": csrf(c), "username": config.ADMIN_USERNAME,
        "password": config.ADMIN_PASSWORD if password is None else password})


def terbit(c, nominal="25", durasi="86400"):
    return c.post("/admin/terbit", data={
        "csrf_token": csrf(c), "nominal": nominal, "durasi": durasi})


def test_halaman_admin_butuh_masuk(klien):
    for url in ("/admin/daftar", "/admin/terbit"):
        r = klien.get(url)
        assert r.status_code == 302 and r.headers["Location"].endswith("/masuk")


def test_beranda_dan_masuk_terbuka(klien):
    assert klien.get("/").status_code == 200
    assert klien.get("/masuk").status_code == 200


def test_post_tanpa_csrf_ditolak(klien):
    r = klien.post("/masuk", data={"username": config.ADMIN_USERNAME,
                                   "password": config.ADMIN_PASSWORD})
    assert r.status_code == 400


def test_kata_sandi_salah(klien):
    r = masuk(klien, "salah-sekali")
    assert r.status_code == 200 and b"salah" in r.data
    assert klien.get("/admin/daftar").status_code == 302


def test_masuk_benar_lalu_keluar(klien):
    assert masuk(klien).status_code == 302
    assert klien.get("/admin/daftar").status_code == 200
    klien.post("/keluar", data={"csrf_token": csrf(klien)})
    assert klien.get("/admin/daftar").status_code == 302


def test_terbit_menampilkan_token_valid_dan_tidak_disimpan(klien):
    masuk(klien)
    r = terbit(klien)
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    token = re.search(r'id="kode">([^<]+)<', r.get_data(as_text=True)).group(1)
    kode, payload = cs.verify_token(token, config.HMAC_KEY)
    assert kode == cs.OK and payload["nominal_liter"] == 25
    v = db.get_voucher(klien.jalur, payload["voucher_id"])
    assert v["status"] == "issued" and v["token_fingerprint"] == cs.fingerprint(token)
    with sqlite3.connect(str(klien.jalur)) as conn:
        isi = " ".join(str(c) for t in ("vouchers", "transaction_logs")
                       for row in conn.execute(f"SELECT * FROM {t}") for c in row)
    assert token not in isi
    assert db.list_logs(klien.jalur)[0]["action"] == "ISSUE"


@pytest.mark.parametrize("nominal", ["0", "1001", "-5", "abc", "", "2.5"])
def test_terbit_nominal_tidak_sah(klien, nominal):
    masuk(klien)
    assert terbit(klien, nominal=nominal).status_code == 400
    assert db.list_vouchers(klien.jalur) == []


def test_terbit_durasi_tidak_sah(klien):
    masuk(klien)
    assert terbit(klien, durasi="999999").status_code == 400


def test_daftar_dan_revoke(klien):
    masuk(klien)
    r = terbit(klien)
    vid = re.search(r"ID voucher</dt><dd class=\"mono\">([0-9a-f]{32})", r.get_data(as_text=True)).group(1)
    assert vid[:8] in klien.get("/admin/daftar").get_data(as_text=True)
    klien.post(f"/admin/revoke/{vid}", data={"csrf_token": csrf(klien)})
    assert db.get_voucher(klien.jalur, vid)["status"] == "revoked"
    assert b"Dibatalkan" in klien.get("/admin/daftar").data


def test_revoke_butuh_masuk_dan_csrf(klien):
    assert klien.post("/admin/revoke/x", data={}).status_code == 400
    r = klien.post("/admin/revoke/x", data={"csrf_token": csrf(klien)})
    assert r.status_code == 302 and r.headers["Location"].endswith("/masuk")