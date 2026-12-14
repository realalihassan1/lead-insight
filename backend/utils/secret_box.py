"""
Encrypt / decrypt secrets (SMTP passwords) stored in the database.

Uses Fernet (AES + HMAC) from the `cryptography` package.

The key comes from:
1. SECRETS_KEY in .env (a Fernet key), if set; otherwise
2. backend/data/secret.key, created automatically on first use.

If the key is lost or changed, saved passwords cannot be decrypted and
must be entered again. Back up secret.key together with leads.db.
"""

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from config.settings import settings


class SecretError(RuntimeError):
    pass


def _key_file() -> Path:
    return Path(settings.database_path).parent / "secret.key"


def _fernet() -> Fernet:
    env_key = os.getenv("SECRETS_KEY", "").strip()
    if env_key:
        try:
            return Fernet(env_key.encode())
        except (ValueError, TypeError):
            raise SecretError("SECRETS_KEY in .env is not a valid Fernet key.")

    path = _key_file()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(Fernet.generate_key())
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return Fernet(path.read_bytes().strip())


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise SecretError(
            "The saved password can't be decrypted (the secret key changed). "
            "Edit the account and enter the password again."
        )
