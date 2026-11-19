"""Mengisi basis data dengan 10 voucher contoh lewat fungsi asli (bukan data tiruan).

Jalankan sekali:  python seed.py
Kode voucher contoh ditulis ke contoh_token.txt agar bisa dicoba di halaman Penebusan
dan Cek voucher. Berkas itu tidak ikut Git. Data seluruhnya fiktif.
"""
import time

import config
import crypto_service as cs
import database as db

JAM, HARI = 3600, 86400


def main(db_path=None, token_path=None):
    db_path = db_path or config.DATABASE_PATH
    token_path = token_path or (config.BASE_DIR / "contoh_token.txt")
    db.init_db(db_path)
    if db.list_vouchers(db_path):
        print("Basis data sudah berisi voucher. Seed dibatalkan agar tidak ada data ganda.")
        return 0
    sekarang = int(time.time())
    # (nominal, terbit sebelum sekarang, durasi, nasib, petugas)
    rencana = [
        (10, 1 * JAM, 7 * HARI, "aktif", None),
        (20, 2 * JAM, 7 * HARI, "aktif", None),
        (20, 3 * JAM, 7 * HARI, "aktif", None),
        (50, 5 * JAM, 30 * HARI, "aktif", None),
        (100, 1 * HARI, 30 * HARI, "aktif", None),
        (20, 2 * HARI, 7 * HARI, "ditebus", "Budi"),
        (50, 2 * HARI, 7 * HARI, "ditebus", "Sari"),
        (10, 1 * HARI, 7 * HARI, "dibatalkan", None),
        (20, 5 * HARI, 1 * HARI, "kedaluwarsa", None),
        (30, 6 * HARI, 2 * HARI, "kedaluwarsa", None),
    ]
    baris_token = []
    for nominal, lalu, durasi, nasib, petugas in rencana:
        terbit = sekarang - lalu
        p = {"voucher_id": cs.new_voucher_id(), "nominal_liter": nominal,
             "issued_at": terbit, "expiry_at": terbit + durasi, "issuer": cs.ISSUER}
        token, sidik = cs.make_token(p, config.HMAC_KEY)
        db.issue_voucher(db_path, p, sidik, now=terbit)
        if nasib == "ditebus":
            db.redeem(db_path, p["voucher_id"], sidik, petugas, now=terbit + JAM)
        elif nasib == "dibatalkan":
            db.revoke_voucher(db_path, p["voucher_id"], now=terbit + JAM)
        baris_token.append(f"{nominal} L | {nasib} | {token}")
    db.sync_expired(db_path, now=sekarang)
    with open(token_path, "w", encoding="utf-8") as f:
        f.write("\n".join(baris_token) + "\n")
    print(f"{len(rencana)} voucher contoh dibuat. Kode voucher ada di {token_path}")
    return len(rencana)


if __name__ == "__main__":
    main()