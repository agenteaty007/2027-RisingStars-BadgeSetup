"""Admin check for staff-only features. Only a salted hash of the keyword is stored."""

import hashlib
import hmac


_SALT = bytes.fromhex("44d7417036c81f2a552ae6e28ca97eaa")
_DIGEST = bytes.fromhex("d2c1a538fcc6a15b27deef562193f3f631e923f0deb4a57672ef2cc32a84c8f0")


def is_admin_keyword(keyword: str) -> bool:
    digest = hashlib.pbkdf2_hmac("sha256", keyword.encode("utf-8"), _SALT, 600_000)
    return hmac.compare_digest(digest, _DIGEST)
