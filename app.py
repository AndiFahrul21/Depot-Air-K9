import base64
import hmac
import io
import json
import re
import secrets
import threading
import time
from datetime import datetime
from functools import wraps

import qrcode
from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)

import config
import crypto_service as cs
import database as db

app = Flask(__name__)
app.secret_key = config.FLASK_SECRET_KEY
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
db.init_db(config.DATABASE_PATH)

LABEL_STATUS = {"issued": "Aktif", "redeemed": "Ditebus",
                "expired": "Kedaluwarsa", "revoked": "Dibatalkan"}
PILIHAN_DURASI = [(3600, "1 jam"), (86400, "1 hari"), (604800, "7 hari"),
                  (2592000, "30 hari"), (20, "20 detik (untuk uji kedaluwarsa)")]
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # batas ukuran permintaan

LABEL_AKSI = {
    "ISSUE": "Penerbitan", "REDEEM_SUCCESS": "Penebusan berhasil", "EXPIRE": "Kedaluwarsa",
    "REVOKE": "Pembatalan", "REDEEM_FAIL_MALFORMED": "Gagal: format salah",
    "REDEEM_FAIL_HMAC": "Gagal: HMAC tidak cocok", "REDEEM_FAIL_PAYLOAD": "Gagal: isi tidak sesuai",
    "REDEEM_FAIL_NOT_FOUND": "Gagal: tidak ditemukan", "REDEEM_FAIL_DOUBLE_SPEND": "Gagal: sudah ditebus",
    "REDEEM_FAIL_REVOKED": "Gagal: dibatalkan", "REDEEM_FAIL_EXPIRED": "Gagal: kedaluwarsa",
    "REDEEM_FAIL_BUSY": "Gagal: sistem sibuk",
}
PESAN_HASIL = {
    "REDEEM_SUCCESS": "Voucher berhasil ditebus.",
    "REDEEM_FAIL_MALFORMED": "Format kode voucher tidak valid.",
    "REDEEM_FAIL_HMAC": "Tanda tangan HMAC tidak cocok. Kode voucher dipalsukan atau isinya diubah.",
    "REDEEM_FAIL_PAYLOAD": "Isi kode voucher tidak sesuai skema.",
    "REDEEM_FAIL_NOT_FOUND": "Voucher tidak ada di basis data.",
    "REDEEM_FAIL_DOUBLE_SPEND": "Voucher ini sudah ditebus sebelumnya.",
    "REDEEM_FAIL_REVOKED": "Voucher ini sudah dibatalkan oleh penerbit.",
    "REDEEM_FAIL_EXPIRED": "Masa berlaku voucher sudah habis.",
    "REDEEM_FAIL_BUSY": "Sistem sedang sibuk. Coba lagi sebentar.",
}
PESAN_CEK = {
    "issued": "Voucher aktif. Tunjukkan kode atau QR ini ke petugas di depot.",
    "redeemed": "Voucher ini sudah ditebus dan tidak bisa dipakai lagi.",
    "revoked": "Voucher ini dibatalkan oleh penerbit.",
    "expired": "Masa berlaku voucher sudah habis.",
}


# ---------- CSRF sederhana ----------
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


@app.before_request
def periksa_csrf():
    if request.method == "POST":
        kirim = request.form.get("csrf_token", "")
        harapan = session.get("csrf", "")
        # Token harus ada di sesi; dua string kosong tidak boleh dianggap cocok.
        if not harapan or not hmac.compare_digest(kirim.encode(), harapan.encode()):
            abort(400, "Token CSRF tidak valid. Muat ulang halaman lalu coba lagi.")


@app.after_request
def header_aman(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if request.endpoint != "static":
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.context_processor
def sisipkan():
    return {"csrf_token": csrf_token, "admin": bool(session.get("admin")),
            "label_status": LABEL_STATUS}


@app.template_filter("waktu")
def filter_waktu(ts):
    return datetime.fromtimestamp(ts).strftime("%d %b %Y %H:%M")


@app.template_filter("kelas_aksi")
def filter_kelas_aksi(aksi):
    if aksi in ("ISSUE", "REDEEM_SUCCESS"):
        return "p-ok"
    if aksi in ("EXPIRE", "REVOKE"):
        return "p-sys"
    return "p-fail"


@app.template_filter("pendek")
def filter_pendek(teks, n=8):
    return teks if len(teks) <= n else teks[:n] + "…"


def admin_wajib(fungsi):
    @wraps(fungsi)
    def bungkus(*a, **k):
        if not session.get("admin"):
            return redirect(url_for("masuk"))
        return fungsi(*a, **k)
    return bungkus


def qr_data_uri(teks):
    img = qrcode.make(teks, box_size=6, border=1)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


# ---------- halaman umum ----------
@app.route("/")
def beranda():
    return render_template("beranda.html")


@app.route("/masuk", methods=["GET", "POST"])
def masuk():
    if session.get("admin"):
        return redirect(url_for("admin_daftar"))
    if request.method == "POST":
        u = request.form.get("username", "").encode()
        p = request.form.get("password", "").encode()
        ok_u = hmac.compare_digest(u, config.ADMIN_USERNAME.encode())
        ok_p = hmac.compare_digest(p, config.ADMIN_PASSWORD.encode())
        if ok_u and ok_p:
            session.clear()  # sesi baru setelah masuk
            session["admin"] = True
            csrf_token()
            return redirect(url_for("admin_daftar"))
        time.sleep(0.4)  # memperlambat tebakan kata sandi
        return render_template("masuk.html", galat="Nama pengguna atau kata sandi salah.")
    return render_template("masuk.html")


@app.route("/keluar", methods=["POST"])
def keluar():
    session.clear()
    return redirect(url_for("beranda"))


# ---------- halaman admin ----------
@app.route("/admin/daftar")
@admin_wajib
def admin_daftar():
    db.sync_expired(config.DATABASE_PATH)
    vouchers = db.list_vouchers(config.DATABASE_PATH)
    hitung = {k: 0 for k in LABEL_STATUS}
    for v in vouchers:
        hitung[v["status"]] += 1
    return render_template("daftar.html", vouchers=vouchers, hitung=hitung)


@app.route("/admin/terbit", methods=["GET", "POST"])
@admin_wajib
def admin_terbit():
    if request.method == "GET":
        return render_template("terbit.html", nominal=20, durasi=604800,
                               pilihan_durasi=PILIHAN_DURASI)
    nominal_teks = request.form.get("nominal", "").strip()
    durasi_teks = request.form.get("durasi", "")
    galat = None
    try:
        nominal = int(nominal_teks)
        durasi = int(durasi_teks)
        if not cs.NOMINAL_MIN <= nominal <= cs.NOMINAL_MAX:
            galat = "Nominal harus antara 1 dan 1000 liter."
        elif durasi not in dict(PILIHAN_DURASI):
            galat = "Masa berlaku tidak valid."
    except ValueError:
        galat = "Nominal harus berupa bilangan bulat."
    if galat:
        return render_template("terbit.html", galat=galat, nominal=nominal_teks,
                               durasi=604800, pilihan_durasi=PILIHAN_DURASI), 400
    sekarang = int(time.time())
    payload = {"voucher_id": cs.new_voucher_id(), "nominal_liter": nominal,
               "issued_at": sekarang, "expiry_at": sekarang + durasi, "issuer": cs.ISSUER}
    token, sidik = cs.make_token(payload, config.HMAC_KEY)
    db.issue_voucher(config.DATABASE_PATH, payload, sidik, now=sekarang)
    # Token hanya ditampilkan di respons ini dan tidak disimpan di mana pun.
    return render_template("hasil.html", token=token, sidik=sidik, payload=payload,
                           qr=qr_data_uri(token))


@app.route("/admin/revoke/<voucher_id>", methods=["POST"])
@admin_wajib
def admin_revoke(voucher_id):
    berhasil, alasan = db.revoke_voucher(config.DATABASE_PATH, voucher_id)
    flash("Voucher dibatalkan." if berhasil else f"Gagal membatalkan: {alasan}.")
    return redirect(url_for("admin_daftar"))

# ---------- halaman petugas ----------
def bersihkan_nama(teks):
    """Nama petugas hanya label: rapikan spasi, 1 sampai 40 karakter yang bisa dicetak."""
    teks = " ".join(teks.split())
    if not 1 <= len(teks) <= 40 or not teks.isprintable():
        return None
    return teks


@app.route("/tebus", methods=["GET", "POST"])
def tebus():
    session.pop("admin", None)
    if request.method == "GET":
        return render_template("tebus.html", token="", petugas="")
    token = request.form.get("token", "").strip()
    nama_mentah = request.form.get("petugas", "")
    petugas = bersihkan_nama(nama_mentah)
    if petugas is None:
        return render_template("tebus.html", token=token, petugas=nama_mentah,
                               galat="Nama petugas wajib diisi (maksimal 40 karakter)."), 400
    # Kotak nominal terisi otomatis dari kode voucher dan boleh diedit petugas.
    nominal_teks = request.form.get("nominal", "").strip()
    token_periksa, catatan, keterangan = token, f"petugas: {petugas}", None
    if nominal_teks:
        try:
            nominal_input = int(nominal_teks)
            if not 1 <= nominal_input <= 1_000_000:
                raise ValueError
        except ValueError:
            return render_template("tebus.html", token=token, petugas=petugas, nominal=nominal_teks,
                                   galat="Nominal harus berupa bilangan bulat positif."), 400
        urai = _urai_tanpa_verifikasi(token)
        if urai and urai[0]["nominal_liter"] != nominal_input:
            # Nominal diubah: bentuk kode dengan nominal itu, tanda tangan lama tetap dipakai.
            asli = urai[0]["nominal_liter"]
            isi = dict(urai[0])
            isi["nominal_liter"] = nominal_input
            token_periksa = cs.b64url_encode(cs.canonicalize(isi)) + "." + urai[1]
            catatan += f"; nominal diubah {asli} menjadi {nominal_input}"
            keterangan = (f"Nominal diubah dari {asli} L menjadi {nominal_input} L, "
                          "sehingga tanda tangan HMAC tidak lagi cocok.")
    sidik = cs.fingerprint(token_periksa)
    kode, payload = cs.verify_token(token_periksa, config.HMAC_KEY)
    nominal = None
    if kode != cs.OK:
        hasil_kode = "REDEEM_FAIL_" + kode
        db.log_event(config.DATABASE_PATH, petugas, hasil_kode, None, sidik, catatan)
    else:
        hasil_kode = db.redeem(config.DATABASE_PATH, payload["voucher_id"], sidik, petugas)
        if hasil_kode == "REDEEM_SUCCESS":
            nominal = payload["nominal_liter"]
    hasil = {"ok": hasil_kode == "REDEEM_SUCCESS", "label": LABEL_AKSI[hasil_kode],
             "pesan": PESAN_HASIL[hasil_kode], "sidik": sidik, "nominal": nominal,
             "keterangan": keterangan}
    return render_template("tebus.html", token=token, petugas=petugas, nominal=nominal_teks,
                           hasil=hasil)


# ---------- halaman pelanggan (tanpa tautan dari beranda) ----------
@app.route("/cek", methods=["GET", "POST"])
def cek():
    if request.method == "GET":
        return render_template("cek.html", token="")
    token = request.form.get("token", "").strip()
    kode, payload = cs.verify_token(token, config.HMAC_KEY)
    if kode != cs.OK:
        return render_template("cek.html", token=token,
                               gagal=PESAN_HASIL["REDEEM_FAIL_" + kode])
    v = db.get_voucher(config.DATABASE_PATH, payload["voucher_id"])
    if v is None:
        return render_template("cek.html", token=token,
                               gagal=PESAN_HASIL["REDEEM_FAIL_NOT_FOUND"])
    status = v["status"]
    if status == "issued" and v["expiry_at"] <= int(time.time()):
        status = "expired"
    # Halaman ini hanya membaca: tidak mengubah status dan tidak mencatat log.
    return render_template("cek.html", token=token, voucher=v, status=status,
                           pesan=PESAN_CEK[status], qr=qr_data_uri(token))


# ---------- audit dan simulasi (admin) ----------
@app.route("/admin/audit")
@admin_wajib
def admin_audit():
    db.sync_expired(config.DATABASE_PATH)
    aksi = request.args.get("aksi", "")
    if aksi not in LABEL_AKSI:
        aksi = ""
    logs = db.list_logs(config.DATABASE_PATH, aksi or None)
    total = len(db.list_logs(config.DATABASE_PATH))
    return render_template("audit.html", logs=logs, aksi=aksi, total=total,
                           label_aksi=LABEL_AKSI)


def _voucher_uji(nominal=10, durasi=3600):
    s = int(time.time())
    p = {"voucher_id": cs.new_voucher_id(), "nominal_liter": nominal,
         "issued_at": s, "expiry_at": s + durasi, "issuer": cs.ISSUER}
    token, sidik = cs.make_token(p, config.HMAC_KEY)
    db.issue_voucher(config.DATABASE_PATH, p, sidik, actor="simulasi", now=s)
    return p, token, sidik


def _skenario_1():
    p, token, sidik = _voucher_uji()
    kode, _ = cs.verify_token(token, config.HMAC_KEY)
    r = db.redeem(config.DATABASE_PATH, p["voucher_id"], sidik, "simulasi")
    return (kode == cs.OK and r == "REDEEM_SUCCESS",
            [f"Voucher 10 L terbit, sidik jari {sidik[:12]}…",
             "Kode voucher lolos verifikasi tiga tahap", f"Hasil: {LABEL_AKSI[r]}"])


def _skenario_2():
    p, token, sidik = _voucher_uji()
    b64, tag = token.split(".")
    isi = json.loads(cs.b64url_decode(b64))
    isi["nominal_liter"] = 1000
    palsu = cs.b64url_encode(cs.canonicalize(isi)) + "." + tag  # tanda tangan lama dipertahankan
    kode, _ = cs.verify_token(palsu, config.HMAC_KEY)
    db.log_event(config.DATABASE_PATH, "simulasi", "REDEEM_FAIL_HMAC", None,
                 cs.fingerprint(palsu), "nominal diubah 10 menjadi 1000")
    asli = db.get_voucher(config.DATABASE_PATH, p["voucher_id"])
    return (kode == cs.HMAC_FAIL and asli["status"] == "issued",
            ["Voucher 10 L terbit", "Nominal diubah menjadi 1000 L, tanda tangan HMAC lama dipertahankan",
             f"Hasil verifikasi: {LABEL_AKSI['REDEEM_FAIL_HMAC']}",
             "Voucher asli tetap berstatus aktif"])


def _skenario_3():
    p, _, sidik = _voucher_uji()
    hasil, pagar = [], threading.Barrier(5)

    def kerja(i):
        pagar.wait()
        hasil.append(db.redeem(config.DATABASE_PATH, p["voucher_id"], sidik, f"simulasi-{i + 1}"))

    thread = [threading.Thread(target=kerja, args=(i,)) for i in range(5)]
    for t in thread:
        t.start()
    for t in thread:
        t.join()
    ok, dup = hasil.count("REDEEM_SUCCESS"), hasil.count("REDEEM_FAIL_DOUBLE_SPEND")
    return (ok == 1 and dup == 4,
            ["Voucher 10 L terbit", "5 permintaan tebus dikirim bersamaan",
             f"Berhasil: {ok} · Ditolak karena sudah ditebus: {dup}"])


SKENARIO = {1: _skenario_1, 2: _skenario_2, 3: _skenario_3}


@app.route("/admin/simulasi", methods=["GET", "POST"])
@admin_wajib
def admin_simulasi():
    hasil = {}
    if request.method == "POST":
        try:
            n = int(request.form.get("skenario", ""))
        except ValueError:
            abort(400)
        if n not in SKENARIO:
            abort(400)
        lulus, baris = SKENARIO[n]()
        hasil[n] = {"lulus": lulus, "baris": baris}
    return render_template("simulasi.html", hasil=hasil)


def _urai_tanpa_verifikasi(token):
    """Membaca isi token TANPA memeriksa tanda tangan. Hanya untuk uji modifikasi manual."""
    bagian = token.strip().split(".")
    if len(bagian) != 2:
        return None
    try:
        isi = json.loads(cs.b64url_decode(bagian[0]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(isi, dict):
        return None
    for nama in ("nominal_liter", "expiry_at"):
        if type(isi.get(nama)) is not int:
            return None
    return isi, bagian[1]


if __name__ == "__main__":
    app.run(debug=True)
