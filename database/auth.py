"""Password hashing for learner accounts (standard library only).

Stored format: pbkdf2_sha256$<iterations>$<salt b64>$<hash b64>
"""
import base64
import hashlib
import hmac
import secrets

ALGORITHM = 'pbkdf2_sha256'
ITERATIONS = 600_000
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256


class AuthError(ValueError):
    """Sign-in or sign-up failed; the message is safe to show to the learner."""


def check_password_rules(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f'Use a password of at least {MIN_PASSWORD_LENGTH} characters')
    if len(password) > MAX_PASSWORD_LENGTH:
        raise AuthError(f'Use a password of at most {MAX_PASSWORD_LENGTH} characters')


def hash_password(password, *, iterations=ITERATIONS):
    check_password_rules(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations)
    encode = lambda b: base64.b64encode(b).decode('ascii')
    return f'{ALGORITHM}${iterations}${encode(salt)}${encode(digest)}'


def verify_password(password, stored):
    """Constant-time check of a password against a stored hash. Never raises on malformed input."""
    if not isinstance(password, str) or not isinstance(stored, str):
        return False
    try:
        algorithm, iterations, salt, expected = stored.split('$')
        if algorithm != ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),
                                     base64.b64decode(salt), int(iterations))
        return hmac.compare_digest(digest, base64.b64decode(expected))
    except (ValueError, TypeError):
        return False
