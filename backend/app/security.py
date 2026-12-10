"""Password hashing.

Passwords are never stored. We store a one-way hash (Argon2), and to log in we
hash what the user typed and compare. Even someone who reads the database can't
get the passwords back.
"""

from pwdlib import PasswordHash

_password_hash = PasswordHash.recommended()  # Argon2id with safe default settings


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _password_hash.verify(password, password_hash)
