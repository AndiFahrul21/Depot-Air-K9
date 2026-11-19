"""Lapisan SQLite: penerbitan, penebusan atomik, pembatalan, sinkronisasi kedaluwarsa.

Setiap fungsi membuka koneksi sendiri (aman untuk banyak thread). Transaksi diatur
manual dengan BEGIN IMMEDIATE agar hanya ada satu penulis pada satu waktu.
"""
import sqlite3
import time
from contextlib import contextmanager

BUSY_TIMEOUT = 5.0  # detik menunggu kunci tulis sebelum REDEEM_FAIL_BUSY

SKEMA = """
CREATE TABLE IF NOT EXISTS vouchers (
    voucher_id        TEXT PRIMARY KEY,
    nominal_liter     INTEGER NOT NULL CHECK (nominal_liter > 0),
    issued_at         INTEGER NOT NULL,
    expiry_at         INTEGER NOT NULL CHECK (expiry_at > issued_at),
    status            TEXT NOT NULL CHECK (status IN ('issued','redeemed','expired','revoked')),
    token_fingerprint TEXT NOT NULL UNIQUE,
    redeemed_at       INTEGER,
    redeemed_by       TEXT
);
CREATE TABLE IF NOT EXISTS transaction_logs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp         INTEGER NOT NULL,
    actor             TEXT NOT NULL,
    action            TEXT NOT NULL,
    voucher_id        TEXT,
    token_fingerprint TEXT NOT NULL,
    details           TEXT NOT NULL
);
"""


def _sekarang() -> int:
    return int(time.time())


@contextmanager
def _koneksi(path, timeout=BUSY_TIMEOUT):
    conn = sqlite3.connect(str(path), timeout=timeout, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def _transaksi(conn):
    """BEGIN IMMEDIATE; COMMIT bila berhasil, ROLLBACK bila ada kesalahan."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _catat(conn, ts, actor, action, voucher_id, fp, details):
    conn.execute(
        "INSERT INTO transaction_logs"
        " (timestamp, actor, action, voucher_id, token_fingerprint, details)"
        " VALUES (?,?,?,?,?,?)",
        (ts, actor, action, voucher_id, fp, details),
    )


def init_db(path):
    with _koneksi(path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SKEMA)


def issue_voucher(path, payload, fp, actor="admin", now=None):
    """Menyimpan voucher baru (status issued) dan log ISSUE dalam satu transaksi."""
    ts = _sekarang() if now is None else now
    with _koneksi(path) as conn:
        with _transaksi(conn):
            conn.execute(
                "INSERT INTO vouchers (voucher_id, nominal_liter, issued_at, expiry_at,"
                " status, token_fingerprint) VALUES (?,?,?,?, 'issued', ?)",
                (payload["voucher_id"], payload["nominal_liter"],
                 payload["issued_at"], payload["expiry_at"], fp),
            )
            _catat(conn, ts, actor, "ISSUE", payload["voucher_id"], fp,
                   f"nominal {payload['nominal_liter']} L")


def log_event(path, actor, action, voucher_id, fp, details, now=None):
    """Mencatat satu kejadian di luar transaksi lain (misalnya token gagal verifikasi)."""
    ts = _sekarang() if now is None else now
    with _koneksi(path) as conn:
        with _transaksi(conn):
            _catat(conn, ts, actor, action, voucher_id, fp, details)


def redeem(path, voucher_id, fp, officer, now=None, timeout=BUSY_TIMEOUT):
    """Penebusan atomik. Mengembalikan kode hasil (string).

    REDEEM_SUCCESS atau REDEEM_FAIL_{NOT_FOUND, DOUBLE_SPEND, REVOKED, EXPIRED, BUSY}.
    """
    with _koneksi(path, timeout) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            return "REDEEM_FAIL_BUSY"  # kunci tulis tidak didapat dalam batas waktu
        try:
            ts = _sekarang() if now is None else now  # waktu diambil setelah kunci didapat
            cur = conn.execute(
                "UPDATE vouchers SET status='redeemed', redeemed_at=?, redeemed_by=?"
                " WHERE voucher_id=? AND status='issued' AND expiry_at > ?",
                (ts, officer, voucher_id, ts),
            )
            if cur.rowcount == 1:
                _catat(conn, ts, officer, "REDEEM_SUCCESS", voucher_id, fp, f"petugas: {officer}")
                kode = "REDEEM_SUCCESS"
            else:
                baris = conn.execute(
                    "SELECT status FROM vouchers WHERE voucher_id=?", (voucher_id,)
                ).fetchone()
                if baris is None:
                    kode = "REDEEM_FAIL_NOT_FOUND"
                elif baris["status"] == "redeemed":
                    kode = "REDEEM_FAIL_DOUBLE_SPEND"
                elif baris["status"] == "revoked":
                    kode = "REDEEM_FAIL_REVOKED"
                else:  # issued tetapi sudah lewat waktu, atau sudah expired
                    kode = "REDEEM_FAIL_EXPIRED"
                    if baris["status"] == "issued":
                        conn.execute(
                            "UPDATE vouchers SET status='expired'"
                            " WHERE voucher_id=? AND status='issued'", (voucher_id,))
                        _catat(conn, ts, "sistem", "EXPIRE", voucher_id, fp,
                               "kedaluwarsa disinkronkan saat penebusan")
                _catat(conn, ts, officer, kode, voucher_id, fp, f"petugas: {officer}")
            conn.execute("COMMIT")
            return kode
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def revoke_voucher(path, voucher_id, actor="admin", now=None):
    """Membatalkan voucher yang masih issued dan belum lewat waktu.

    Mengembalikan (berhasil, alasan).
    """
    ts = _sekarang() if now is None else now
    with _koneksi(path) as conn:
        with _transaksi(conn):
            cur = conn.execute(
                "UPDATE vouchers SET status='revoked'"
                " WHERE voucher_id=? AND status='issued' AND expiry_at > ?",
                (voucher_id, ts),
            )
            if cur.rowcount == 1:
                fp = conn.execute("SELECT token_fingerprint FROM vouchers WHERE voucher_id=?",
                                  (voucher_id,)).fetchone()["token_fingerprint"]
                _catat(conn, ts, actor, "REVOKE", voucher_id, fp, "dibatalkan oleh admin")
                return True, ""
            baris = conn.execute("SELECT status FROM vouchers WHERE voucher_id=?",
                                 (voucher_id,)).fetchone()
            if baris is None:
                return False, "voucher tidak ditemukan"
            if baris["status"] == "issued":
                return False, "voucher sudah kedaluwarsa"
            return False, f"status voucher sudah {baris['status']}"


def sync_expired(path, now=None):
    """Mengubah voucher issued yang sudah lewat waktu menjadi expired. Mengembalikan jumlahnya."""
    ts = _sekarang() if now is None else now
    with _koneksi(path) as conn:
        with _transaksi(conn):
            baris = conn.execute(
                "SELECT voucher_id, token_fingerprint FROM vouchers"
                " WHERE status='issued' AND expiry_at <= ?", (ts,)).fetchall()
            for b in baris:
                conn.execute("UPDATE vouchers SET status='expired'"
                             " WHERE voucher_id=? AND status='issued'", (b["voucher_id"],))
                _catat(conn, ts, "sistem", "EXPIRE", b["voucher_id"], b["token_fingerprint"],
                       "kedaluwarsa disinkronkan")
            return len(baris)


def get_voucher(path, voucher_id):
    with _koneksi(path) as conn:
        r = conn.execute("SELECT * FROM vouchers WHERE voucher_id=?", (voucher_id,)).fetchone()
        return dict(r) if r else None


def list_vouchers(path):
    with _koneksi(path) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM vouchers ORDER BY issued_at DESC, voucher_id")]


def list_logs(path, action=None, limit=500):
    with _koneksi(path) as conn:
        if action:
            q = conn.execute("SELECT * FROM transaction_logs WHERE action=?"
                             " ORDER BY id DESC LIMIT ?", (action, limit))
        else:
            q = conn.execute("SELECT * FROM transaction_logs ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in q]