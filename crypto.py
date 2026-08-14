"""Field-level encryption for sensitive visitor data (name, phone number,
vehicle number) and visitor photo files.

Uses Fernet (AES-128-CBC + HMAC-SHA256, from the `cryptography` package) --
a well-vetted, easy-to-use symmetric encryption recipe rather than hand-rolled
crypto. This encrypts the data AT REST (database columns via encrypt_value/
decrypt_value, photo files on disk via encrypt_bytes/decrypt_bytes) so
someone with raw database/backup/filesystem access, without the key, can't
read names, phone numbers, vehicle numbers, or view photos -- which is a
different and complementary protection to disk/filesystem-level encryption
(which protects against physical disk theft, but not against someone with
legitimate DB/file access or a backup dump).

Key management:
- The key lives in DATA_ENCRYPTION_KEY (an env var, set in .env -- see
  .env.example), NEVER in code or committed to source control. The same
  key is used for both the database fields and photo files -- there's
  just one key to protect and back up, not a separate one per data type.
- Generate one with:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
- BACK THIS KEY UP SEPARATELY FROM YOUR DATABASE BACKUPS. If it's lost,
  every encrypted visitor name, phone number, vehicle number, and photo
  becomes permanently unreadable -- there is no recovery path, by design
  (that's what makes it real encryption rather than obfuscation). A
  database or photos/ backup without the matching key is useless for
  this data.
- Rotating the key requires re-encrypting all existing data (and photos)
  with the new key first (decrypt with old, encrypt with new) -- there's
  no built-in key-rotation/versioning here; if you need that, treat it as
  a followup.
"""
import os

from cryptography.fernet import Fernet, InvalidToken


def _get_fernet():
    key = os.environ.get("DATA_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError(
            "DATA_ENCRYPTION_KEY is not set. Visitor name, phone number, "
            "vehicle number, and photos are encrypted at rest and this key "
            "is required to read or write them.\n"
            "Generate one with:\n"
            '  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"\n'
            "and set it as DATA_ENCRYPTION_KEY in your .env file (see .env.example).\n"
            "IMPORTANT: back this key up separately from your database backups -- "
            "if it's lost, all encrypted visitor data and photos become "
            "permanently unrecoverable, even with a full backup."
        )
    try:
        return Fernet(key.encode("ascii") if isinstance(key, str) else key)
    except Exception as e:
        raise RuntimeError(
            f"DATA_ENCRYPTION_KEY is set but is not a valid Fernet key ({e}). "
            "It must be exactly what Fernet.generate_key() produces -- a "
            "44-character urlsafe-base64 string. Check for truncation or "
            "extra whitespace if you copy-pasted it into .env."
        )


def validate_encryption_key():
    """Call at app startup to fail fast and loudly on a missing/invalid key,
    rather than the first time a visitor checks in. Raises RuntimeError with
    a clear message (see _get_fernet) if something's wrong."""
    _get_fernet()


def encrypt_value(plaintext):
    """Returns None/"" unchanged (no point encrypting an empty phone number
    field, and it keeps optional fields optional); otherwise returns the
    Fernet-encrypted token as a string, ready to store in a TEXT column."""
    if plaintext is None or plaintext == "":
        return plaintext
    f = _get_fernet()
    return f.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_value(ciphertext):
    """Inverse of encrypt_value(). If the stored value isn't a valid Fernet
    token -- most likely pre-encryption plaintext data that hasn't been
    migrated yet via `flask encrypt-existing-data` -- it's returned as-is
    rather than raising, so old rows remain readable (still as plaintext)
    instead of crashing the page. Run the migration command to bring
    historical rows fully under encryption."""
    if ciphertext is None or ciphertext == "":
        return ciphertext
    f = _get_fernet()
    try:
        return f.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ciphertext


def is_encrypted(raw_value):
    """True if raw_value is a valid Fernet token under the current key.
    Used by the encrypt-existing-data migration to skip rows that are
    already encrypted, making that command safe to re-run."""
    if raw_value is None or raw_value == "":
        return True  # nothing to encrypt
    f = _get_fernet()
    try:
        f.decrypt(raw_value.encode("ascii"))
        return True
    except (InvalidToken, ValueError):
        return False


def encrypt_bytes(data):
    """Byte-oriented counterpart to encrypt_value(), for photo files rather
    than database text columns -- no utf-8 encoding involved, Fernet
    operates on the raw image bytes directly. Returns b"" unchanged."""
    if not data:
        return data
    f = _get_fernet()
    return f.encrypt(data)


def decrypt_bytes(data):
    """Inverse of encrypt_bytes(). Same graceful-fallback behavior as
    decrypt_value(): if the file's bytes aren't a valid Fernet token --
    most likely a plaintext photo saved before photo encryption was added,
    not yet migrated via `flask encrypt-existing-photos` -- the original
    bytes are returned as-is rather than raising, so old photos still
    display correctly instead of erroring."""
    if not data:
        return data
    f = _get_fernet()
    try:
        return f.decrypt(data)
    except (InvalidToken, ValueError):
        return data


def is_encrypted_bytes(raw_bytes):
    """Byte-oriented counterpart to is_encrypted(), for the
    encrypt-existing-photos migration command."""
    if not raw_bytes:
        return True  # nothing to encrypt
    f = _get_fernet()
    try:
        f.decrypt(raw_bytes)
        return True
    except (InvalidToken, ValueError):
        return False
