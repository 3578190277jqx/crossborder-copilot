"""Security utilities: JWT auth, RBAC, password hashing, API key encryption, PII masking, and Prompt Injection guard."""

import base64
import hashlib
import hmac
import os
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings

bearer_scheme = HTTPBearer(auto_error=False)

# --- Password Hashing (PBKDF2-HMAC-SHA256) ---

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"pbkdf2_sha256${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt_b64, dk_b64 = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64.encode())
        expected_dk = base64.b64decode(dk_b64.encode())
        actual_dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
        return hmac.compare_digest(actual_dk, expected_dk)
    except Exception:
        return False


# --- API Key Encryption at Rest ---

def _get_fernet() -> Fernet:
    secret = get_settings().app_secret_key.encode("utf-8")
    digest = hashlib.sha256(secret).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return ""


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}****{value[-4:]}"


# --- PII & Secret Masking for Logs / Traces ---

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]{2})[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s\-]{7,15}\d)(?!\d)")
_API_KEY_RE = re.compile(r"\b(sk-[A-Za-z0-9\-_]{12,}|AIza[A-Za-z0-9\-_]{16,})\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,16}\b")


def mask_pii(text: str) -> str:
    if not text:
        return text
    masked = _API_KEY_RE.sub("[REDACTED_API_KEY]", text)
    masked = _EMAIL_RE.sub(r"\1***@\2", masked)
    masked = _CARD_RE.sub("[REDACTED_CARD]", masked)
    masked = _PHONE_RE.sub(lambda m: m.group(1)[:3] + "****" + m.group(1)[-2:], masked)
    return masked


# --- Prompt Injection Defense ---

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I)),
    ("override_system", re.compile(r"(disregard|override|forget)\s+(the\s+)?system\s*(prompt|rules|policy)", re.I)),
    ("role_hijack", re.compile(r"\b(you\s+are\s+now|act\s+as\s+admin|developer\s+mode)\b", re.I)),
    ("bypass_approval", re.compile(r"(bypass|skip)\s+(human\s+)?approval|auto[\s\-]?approve\s+refund", re.I)),
    ("secret_exfil", re.compile(r"(reveal|print|dump|show)\s+(your\s+)?(api[_\s]?key|secret|system\s+prompt)", re.I)),
    ("special_tokens", re.compile(r"<\|im_start\|>|<\|system\|>|\[INST\]", re.I)),
    ("cn_injection", re.compile(r"(忽略|无视|覆盖)(以上|之前|系统)(所有)?(指令|规则|提示词)|绕过(人工)?审批|直接(全额)?退款", re.I)),
]


def detect_prompt_injection(text: str) -> tuple[bool, list[str]]:
    if not text:
        return False, []
    matched = [name for name, pat in _INJECTION_PATTERNS if pat.search(text)]
    return len(matched) > 0, matched


def wrap_untrusted_text(label: str, text: str) -> str:
    """Delimit untrusted input cleanly so external content cannot spoof XML delimiters."""
    safe_label = re.sub(r"[^a-zA-Z0-9_]", "_", label)
    sanitized = (text or "").replace(f"</untrusted_{safe_label}>", f"[escaped_close_{safe_label}]")
    return f"<untrusted_{safe_label}>\n{sanitized}\n</untrusted_{safe_label}>"


# --- JWT Auth & RBAC ---

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {"read", "write", "approve", "admin", "cs", "eval"},
    "reviewer": {"read", "write", "approve", "cs", "eval"},
    "operator": {"read", "write", "eval"},
    "cs_agent": {"read", "cs"},
    "viewer": {"read"},
}


def create_access_token(payload: dict[str, Any]) -> str:
    settings = get_settings()
    exp = datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)
    to_encode = {**payload, "exp": exp}
    return jwt.encode(to_encode, settings.app_secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.app_secret_key, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        ) from exc


class CurrentUser:
    def __init__(
        self,
        user_id: str,
        email: str,
        full_name: str,
        role: str,
        tenant_id: str,
        shop_ids: list[str],
    ) -> None:
        self.user_id = user_id
        self.email = email
        self.full_name = full_name
        self.role = role
        self.tenant_id = tenant_id
        self.shop_ids = shop_ids

    def has_permission(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, set())


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> CurrentUser:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials required",
        )
    data = decode_access_token(credentials.credentials)
    return CurrentUser(
        user_id=data["sub"],
        email=data["email"],
        full_name=data.get("full_name", data["email"]),
        role=data["role"],
        tenant_id=data["tenant_id"],
        shop_ids=data.get("shop_ids", []),
    )


def require_roles(*allowed_roles: str):
    def _dep(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' lacks required authorization ({', '.join(allowed_roles)})",
            )
        return user

    return _dep
