import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import app as aplikasi
import config
import crypto_service as cs
import database as db
import seed


@pytest.fixture
def klien(tmp_path, monkeypatch):
    jalur = tmp_path / "petugas_uji.db"
    monkeypatch.setattr(config, "DATABASE_PATH", jalur)
    db.init_db(jalur)
    aplikasi.app.config["TESTING"] = True
    with aplikasi.app.test_client() as c:
        c.jalur = jalur
        yield c


def csrf(c, url="/tebus"):
    c.get(url)
    with c.session_transaction() as s:
        return s["csrf"]


def masuk_admin(c):
    return c.post("/masuk", data={"csrf_token": csrf(c, "/masuk"),
                                  "username": config.ADMIN_USERNAME,
                                  "password": config.ADMIN_PASSWORD})


def buat(klien, nominal=20, terbit_lalu=0, durasi=86400):
    s = int(time.time()) - terbit_lalu
    p = {"voucher_id": cs.new_voucher_id(), "nominal_liter": nominal,
         "issued_at": s, "expiry_at": s + durasi, "issuer": cs.ISSUER}
    token, sidik = cs.make_token(p, config.HMAC_KEY)
    db.issue_voucher(klien.jalur, p, sidik, now=s)
    return p, token, sidik


def tebus(c, token, petugas="Budi"):
    return c.post("/tebus", data={"csrf_token": csrf(c), "token": token, "petugas": petugas})


def cek(c, token):
    return c.post("/cek", data={"csrf_token": csrf(c, "/cek"), "token": token})


def jumlah_log(klien):
    return len(db.list_logs(klien.jalur))


# ---------- penebusan ----------
def test_halaman_petugas_dan_pelanggan_terbuka(klien):
    assert klien.get("/tebus").status_code == 200
    assert klien.get("/cek").status_code == 200


def test_tebus_berhasil_lalu_ganda_ditolak(klien):
    p, token, _ = buat(klien)
    r = tebus(klien, token)
    assert r.status_code == 200 and "Berhasil" in r.get_data(as_text=True)
    v = db.get_voucher(klien.jalur, p["voucher_id"])
    assert v["status"] == "redeemed" and v["redeemed_by"] == "Budi"
    r2 = tebus(klien, token, "Sari")
    assert "sudah ditebus" in r2.get_data(as_text=True)
    assert db.get_voucher(klien.jalur, p["voucher_id"])["redeemed_by"] == "Budi"


def test_token_dipalsukan_ditolak_dan_dicatat(klien):
    p, token, _ = buat(klien, nominal=10)
    b64, tag = token.split(".")
    isi = cs.b64url_decode(b64).replace(b'"nominal_liter":10', b'"nominal_liter":99')
    palsu = cs.b64url_encode(isi) + "." + tag
    r = tebus(klien, palsu)
    assert "HMAC" in r.get_data(as_text=True)
    assert db.get_voucher(klien.jalur, p["voucher_id"])["status"] == "issued"
    log = db.list_logs(klien.jalur, "REDEEM_FAIL_HMAC")[0]
    assert log["voucher_id"] is None and log["token_fingerprint"] == cs.fingerprint(palsu)


def test_token_sampah_malformed(klien):
    r = tebus(klien, "bukan-token")
    assert "Format kode voucher tidak valid" in r.get_data(as_text=True)
    assert db.list_logs(klien.jalur)[0]["action"] == "REDEEM_FAIL_MALFORMED"


def test_tebus_kedaluwarsa_dan_dibatalkan(klien):
    _, kadaluwarsa, _ = buat(klien, terbit_lalu=500, durasi=100)
    assert "Masa berlaku" in tebus(klien, kadaluwarsa).get_data(as_text=True)
    p, dibatal, _ = buat(klien)
    db.revoke_voucher(klien.jalur, p["voucher_id"])
    assert "dibatalkan" in tebus(klien, dibatal).get_data(as_text=True)


def test_voucher_tidak_ada_di_basis_data(klien):
    p = {"voucher_id": cs.new_voucher_id(), "nominal_liter": 5,
         "issued_at": int(time.time()), "expiry_at": int(time.time()) + 100, "issuer": cs.ISSUER}
    token, _ = cs.make_token(p, config.HMAC_KEY)  # sah, tetapi tidak pernah diterbitkan
    assert "tidak ada di basis data" in tebus(klien, token).get_data(as_text=True)
    assert db.list_logs(klien.jalur)[0]["voucher_id"] == p["voucher_id"]


def test_nama_petugas_wajib_dan_dibersihkan(klien):
    p, token, _ = buat(klien)
    assert tebus(klien, token, "   ").status_code == 400
    assert tebus(klien, token, "x" * 41).status_code == 400
    assert jumlah_log(klien) == 1  # hanya log ISSUE, tidak ada percobaan yang tercatat
    assert tebus(klien, token, "  Budi   Santoso ").status_code == 200
    assert db.get_voucher(klien.jalur, p["voucher_id"])["redeemed_by"] == "Budi Santoso"


def test_token_utuh_tidak_masuk_log(klien):
    _, token, _ = buat(klien)
    tebus(klien, token)
    semua = " ".join(str(v) for l in db.list_logs(klien.jalur) for v in l.values())
    assert token not in semua


# ---------- cek pelanggan ----------
def test_cek_hanya_membaca(klien):
    p, token, _ = buat(klien, nominal=40)
    sebelum = jumlah_log(klien)
    r = cek(klien, token).get_data(as_text=True)
    assert "40 liter" in r and "Aktif" in r and "data:image/png;base64" in r
    assert jumlah_log(klien) == sebelum
    assert db.get_voucher(klien.jalur, p["voucher_id"])["status"] == "issued"


def test_cek_status_ditebus_dan_kedaluwarsa(klien):
    _, token, _ = buat(klien)
    tebus(klien, token)
    assert "Ditebus" in cek(klien, token).get_data(as_text=True)
    _, lewat, _ = buat(klien, terbit_lalu=500, durasi=100)
    assert "Kedaluwarsa" in cek(klien, lewat).get_data(as_text=True)


def test_cek_token_palsu(klien):
    r = cek(klien, "abc.def").get_data(as_text=True)
    assert "tidak valid" in r and "data:image/png" not in r


# ---------- audit dan simulasi ----------
def test_audit_dan_simulasi_butuh_masuk(klien):
    for url in ("/admin/audit", "/admin/simulasi"):
        assert klien.get(url).status_code == 302


def test_audit_filter_dan_pelepasan_html(klien):
    _, token, _ = buat(klien)
    tebus(klien, token, "<script>x</script>")
    masuk_admin(klien)
    halaman = klien.get("/admin/audit").get_data(as_text=True)
    assert "&lt;script&gt;" in halaman and "<script>x" not in halaman
    hanya = klien.get("/admin/audit?aksi=ISSUE").get_data(as_text=True)
    assert "Penebusan berhasil</span>" not in hanya
    assert klien.get("/admin/audit?aksi=ngawur").status_code == 200  # filter tidak sah diabaikan


@pytest.mark.parametrize("n", [1, 2, 3])
def test_simulasi_lulus(klien, n):
    masuk_admin(klien)
    r = klien.post("/admin/simulasi", data={"csrf_token": csrf(klien, "/admin/simulasi"),
                                            "skenario": str(n)})
    assert r.status_code == 200 and "LULUS" in r.get_data(as_text=True)


def test_simulasi_3_hanya_satu_berhasil_di_basis_data(klien):
    masuk_admin(klien)
    klien.post("/admin/simulasi", data={"csrf_token": csrf(klien, "/admin/simulasi"), "skenario": "3"})
    assert len(db.list_logs(klien.jalur, "REDEEM_SUCCESS")) == 1
    assert len(db.list_logs(klien.jalur, "REDEEM_FAIL_DOUBLE_SPEND")) == 4


def test_simulasi_skenario_tidak_sah(klien):
    masuk_admin(klien)
    for nilai in ("9", "abc", ""):
        r = klien.post("/admin/simulasi", data={"csrf_token": csrf(klien, "/admin/simulasi"),
                                                "skenario": nilai})
        assert r.status_code == 400


# ---------- seed ----------
def test_seed_membuat_10_voucher_dan_tidak_ganda(tmp_path):
    jalur, berkas = tmp_path / "seed.db", tmp_path / "token.txt"
    assert seed.main(jalur, berkas) == 10
    status = [v["status"] for v in db.list_vouchers(jalur)]
    assert status.count("issued") == 5 and status.count("redeemed") == 2
    assert status.count("revoked") == 1 and status.count("expired") == 2
    baris = berkas.read_text(encoding="utf-8").strip().splitlines()
    assert len(baris) == 10
    for b in baris:
        kode, _ = cs.verify_token(b.split(" | ")[2], config.HMAC_KEY)
        assert kode == cs.OK
    assert seed.main(jalur, berkas) == 0  # tidak membuat data ganda
    assert len(db.list_vouchers(jalur)) == 10


def test_halaman_pelanggan_terpisah_dari_navbar(klien):
    cek_html = klien.get("/cek").get_data(as_text=True)
    assert "Petugas</a>" not in cek_html and ">Admin</a>" not in cek_html
    for url in ("/", "/masuk", "/tebus"):
        h = klien.get(url).get_data(as_text=True)
        assert 'href="/cek"' not in h  # tidak ada tautan ke halaman pelanggan



# ---------- kotak nominal di halaman petugas ----------
def tebus_nominal(c, token, nominal, petugas="Budi"):
    return c.post("/tebus", data={"csrf_token": csrf(c), "token": token,
                                  "petugas": petugas, "nominal": nominal})


def test_nominal_tidak_diubah_berhasil(klien):
    p, token, _ = buat(klien, nominal=20)
    html = tebus_nominal(klien, token, "20").get_data(as_text=True)
    assert "Berhasil" in html and "20 liter" in html
    assert db.get_voucher(klien.jalur, p["voucher_id"])["status"] == "redeemed"


def test_nominal_diubah_ditolak_hmac_dan_voucher_tidak_hangus(klien):
    p, token, sidik_asli = buat(klien, nominal=20)
    html = tebus_nominal(klien, token, "30").get_data(as_text=True)
    assert "Ditolak" in html and "HMAC" in html
    assert "Nominal diubah dari 20 L menjadi 30 L" in html
    assert db.get_voucher(klien.jalur, p["voucher_id"])["status"] == "issued"
    log = db.list_logs(klien.jalur, "REDEEM_FAIL_HMAC")[0]
    assert log["voucher_id"] is None and "nominal diubah 20 menjadi 30" in log["details"]
    assert log["token_fingerprint"] != sidik_asli
    # percobaan ulang dengan nominal yang benar tetap berhasil
    assert "Berhasil" in tebus_nominal(klien, token, "20").get_data(as_text=True)


def test_nominal_kosong_tetap_diproses_seperti_biasa(klien):
    _, token, _ = buat(klien, nominal=20)
    assert "Berhasil" in tebus_nominal(klien, token, "").get_data(as_text=True)


@pytest.mark.parametrize("nilai", ["abc", "0", "-5", "2.5", "99999999"])
def test_nominal_tidak_sah_ditolak_tanpa_catatan(klien, nilai):
    p, token, _ = buat(klien)
    sebelum = jumlah_log(klien)
    assert tebus_nominal(klien, token, nilai).status_code == 400
    assert jumlah_log(klien) == sebelum
    assert db.get_voucher(klien.jalur, p["voucher_id"])["status"] == "issued"


def test_halaman_petugas_punya_kotak_nominal_otomatis(klien):
    html = klien.get("/tebus").get_data(as_text=True)
    assert 'name="nominal"' in html and "TextDecoder" in html