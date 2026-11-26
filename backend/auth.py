import hashlib
import secrets
import uuid

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from psycopg.errors import UniqueViolation

from backend.config import settings
from backend.database import clean_row, execute, fetch_all, fetch_one

router = APIRouter(prefix="/auth")


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return salt + "$" + digest


def verify_password(password, stored):
    salt, digest = stored.split("$", 1)
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return secrets.compare_digest(check, digest)


def clean_email(email):
    value = email.strip().lower()
    if "@" not in value or value.startswith("@") or value.endswith("@"):
        raise HTTPException(status_code=400, detail="Enter a valid email")
    if " " in value:
        raise HTTPException(status_code=400, detail="Enter a valid email")
    return value


def public_user(row):
    return {
        "id": str(row["id"]),
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "is_active": row["is_active"],
    }


def ensure_admin():
    existing = fetch_one("SELECT id FROM users WHERE email = %s", (settings.admin_email,))
    if existing:
        return
    execute(
        """
        INSERT INTO users (id, full_name, email, password_hash, role, is_active)
        VALUES (%s, %s, %s, %s, 'admin', TRUE)
        """,
        (
            uuid.uuid4(),
            settings.admin_name,
            settings.admin_email,
            hash_password(settings.admin_password),
        ),
    )


def current_user(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Please log in")
    user = fetch_one("SELECT * FROM users WHERE id = %s", (user_id,))
    if user is None or not user["is_active"]:
        request.session.clear()
        raise HTTPException(status_code=401, detail="Please log in")
    return user


def require_admin(request: Request):
    user = current_user(request)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access is required")
    return user


class RegisterIn(BaseModel):
    full_name: str
    email: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str


class ActiveIn(BaseModel):
    is_active: bool


@router.post("/register")
def register_writer(body: RegisterIn, request: Request):
    require_admin(request)
    full_name = body.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=400, detail="Enter the writer's name")
    if len(body.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    email = clean_email(body.email)
    try:
        execute(
            """
            INSERT INTO users (id, full_name, email, password_hash, role, is_active)
            VALUES (%s, %s, %s, %s, 'writer', TRUE)
            """,
            (uuid.uuid4(), full_name, email, hash_password(body.password)),
        )
    except UniqueViolation:
        raise HTTPException(status_code=400, detail="That email is already registered")
    user = fetch_one("SELECT * FROM users WHERE email = %s", (email,))
    return public_user(user)


@router.post("/login")
def login(body: LoginIn, request: Request):
    email = clean_email(body.email)
    user = fetch_one("SELECT * FROM users WHERE email = %s", (email,))
    if user is None or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Email or password is incorrect")
    if not user["is_active"]:
        raise HTTPException(status_code=403, detail="This account is inactive")
    request.session["user_id"] = str(user["id"])
    return public_user(user)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    return public_user(current_user(request))


@router.get("/users")
def list_users(request: Request):
    require_admin(request)
    rows = fetch_all("SELECT * FROM users ORDER BY created_at")
    return [public_user(row) for row in rows]


@router.put("/users/{user_id}/active")
def set_user_active(user_id: str, body: ActiveIn, request: Request):
    admin = require_admin(request)
    if str(admin["id"]) == user_id and not body.is_active:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
    user = fetch_one("SELECT * FROM users WHERE id = %s", (user_id,))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    execute("UPDATE users SET is_active = %s WHERE id = %s", (body.is_active, user_id))
    updated = fetch_one("SELECT * FROM users WHERE id = %s", (user_id,))
    return public_user(updated)


@router.get("/setup")
def public_setup():
    return {
        "google_service_account_email": settings.google_service_account_email,
        "placeholder_example": "<img>photo.jpg</img>",
    }
