"""Memuat konfigurasi dari .env. Membuat .env dengan rahasia acak bila belum ada."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"


def _buat_env_bila_belum_ada():
    if ENV_PATH.exists():
        return
    isi = (
        f"HMAC_SECRET_KEY={secrets.token_hex(32)}\n"
        f"FLASK_SECRET_KEY={secrets.token_hex(32)}\n"
        f"ADMIN_PASSWORD={secrets.token_urlsafe(12)}\n"
    )
    ENV_PATH.write_text(isi, encoding="utf-8")


_buat_env_bila_belum_ada()
load_dotenv(ENV_PATH)

HMAC_KEY = bytes.fromhex(os.environ["HMAC_SECRET_KEY"])
FLASK_SECRET_KEY = os.environ["FLASK_SECRET_KEY"]
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]
DATABASE_PATH = BASE_DIR / "voucher.db"
