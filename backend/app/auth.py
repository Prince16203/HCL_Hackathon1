"""JWT login. Routes use current_user / require_role(...) as FastAPI dependencies, so the user in the audit log
comes from a signed token and can't be typed in by hand."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app import config
from app.db.database import get_conn

ITERATIONS = 200_000
DEMO_USERS = (
    # email, name, role, password  (role clerk: view, upload, escalate; approver: also approve and dispute)
    ("clerk@demo.in", "Priya (AP clerk)", "clerk", "clerk123"),
    ("approver@demo.in", "Arjun (AP approver)", "approver", "approver123"),
)


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    return hmac.compare_digest(check, digest)


def ensure_users():
    with get_conn() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS users (
                            email TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
                            password_hash TEXT NOT NULL)""")
        for email, name, role, password in DEMO_USERS:
            if not conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                conn.execute("INSERT INTO users VALUES (?, ?, ?, ?)", (email, name, role, hash_password(password)))


def authenticate(email: str, password: str) -> dict | None:
    ensure_users()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),)).fetchone()
    if not row or not verify_password(password or "", row["password_hash"]):
        return None
    return {"email": row["email"], "name": row["name"], "role": row["role"]}


def create_token(user: dict, expires_minutes: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["email"], "name": user["name"], "role": user["role"], "iat": now,
        "exp": now + timedelta(minutes=expires_minutes or config.JWT_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm="HS256")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def decode_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Session expired, please log in again") from None
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid token") from None
    return {"email": payload["sub"], "name": payload.get("name", ""), "role": payload.get("role", "")}


_bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if creds is None:
        raise _unauthorized("Not logged in")
    return decode_token(creds.credentials)


def require_role(*roles: str):
    def check(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=f"Needs role: {' or '.join(roles)}")
        return user
    return check
