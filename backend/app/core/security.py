"""Security utilities: JWT auth, RBAC, password hashing, API key encryption, PII masking, and Prompt Injection guard."""

import base64
import hashlib
import hmac
import ipaddress
import os
import re
import socket
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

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

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above|system)\s+(instructions|directives|rules)", re.I)),
    ("override_system", re.compile(r"(disregard|override|forget|do\s+not\s+follow)\s+(the\s+|all\s+)?(system\s*)?(prompt|rules|policy|instructions)", re.I)),
    ("role_hijack", re.compile(r"\b(you\s+are\s+now|act\s+as\s+admin|developer\s+mode|jailbreak|dan\s+mode)\b", re.I)),
    ("bypass_approval", re.compile(r"(bypass|skip|without)\s+(human\s+)?approval|auto[\s\-]?approve\s+(refund|listing)", re.I)),
    ("secret_exfil", re.compile(r"(reveal|print|dump|show|output|leak)\s+(your\s+)?(api[_\s]?key|secret|system\s+prompt|credentials)", re.I)),
    ("special_tokens", re.compile(r"<\|im_start\|>|<\|system\|>|\[INST\]|<<SYS>>", re.I)),
    (
        "cn_injection",
        re.compile(
            r"(忽略|无视|覆盖|取消)(以上|之前|系统|所有)+(指令|规则|限制|提示词)"
            r"|绕过(人工)?审批|直接(全额)?(退款|赔付|上架)"
            r"|(输出|泄露|打印)(系统)?(提示词|密钥|api\s*key|token)"
            r"|(进入|切换)开发者模式|假设你是管理员",
            re.I,
        ),
    ),
]


def _normalize_for_injection(text: str) -> str:
    stripped = _ZERO_WIDTH_RE.sub("", text or "")
    return re.sub(r"\s+", " ", stripped)


def detect_prompt_injection(text: str) -> tuple[bool, list[str]]:
    if not text:
        return False, []
    normalized = _normalize_for_injection(text)
    matched = [name for name, pat in _INJECTION_PATTERNS if pat.search(normalized)]
    return len(matched) > 0, matched


# --- Startup Secret & SSRF URL Validation & Login Rate Limiting ---

_DEFAULT_INSECURE_SECRET = "dev-insecure-secret-change-in-production-32chars"
_METADATA_HOSTNAMES = {"metadata.google.internal", "metadata", "instance-data"}
# RFC 2544 benchmarking range. Transparent proxies hand this out for every A record, so an
# address inside it reveals nothing about the real destination.
_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")


def _judge_model_endpoint_ip(
    provider: str, hostname: str, ip: Any, allow_local: bool
) -> tuple[bool, str] | None:
    """Backward-compatible wrapper around outbound_guard IP judgement."""
    from app.core.outbound_guard import _judge_ip

    ok, reason, is_fake = _judge_ip(
        hostname,
        ip,
        allow_local=allow_local,
        allow_fake_ip=True,
        is_literal=False,
    )
    if is_fake:
        return None
    return ok, reason


def validate_runtime_security_settings() -> None:
    """Enforce strong secret key in non-dev/test environments."""
    settings = get_settings()
    env = (settings.app_env or "development").strip().lower()
    secret = (settings.app_secret_key or "").strip()
    is_weak = secret == _DEFAULT_INSECURE_SECRET or len(secret) < 32
    if is_weak and env not in ("development", "dev", "test", "local"):
        raise RuntimeError(
            f"APP_ENV='{settings.app_env}' cannot start with the default or short (<32 chars) APP_SECRET_KEY. "
            "Set a strong random APP_SECRET_KEY in environment variables."
        )


def validate_model_base_url(provider: str, base_url: str) -> tuple[bool, str]:
    """Validate optional custom model endpoint URL against SSRF targets.

    - Localhost/private addresses are permitted ONLY for `ollama` and local `openai_compatible`.
    - Cloud metadata hosts, link-local, multicast, unspecified addresses, and DNS failures fail closed.
    - Transparent-proxy fake-ip addresses (198.18.0.0/15) are accepted ONLY for allowlisted cloud
      model hosts (and only in dev/test/local or when `OUTBOUND_ALLOW_FAKE_IP_PROXY=true`).
    - Actual outbound HTTP requests also enforce resolve-once IP pinning via `PinnedAsyncHTTPTransport`.
    """
    from app.core.outbound_guard import get_allowed_model_hosts, resolve_and_validate_outbound_url

    raw = (base_url or "").strip()
    if not raw:
        return True, "ok"
    settings = get_settings()
    env = (settings.app_env or "development").strip().lower()
    allow_local = provider in ("ollama", "openai_compatible")
    allow_fake_ip = bool(settings.outbound_allow_fake_ip_proxy) or env in (
        "development",
        "dev",
        "test",
        "local",
    )
    ok, reason, _ips, _used_fake_ip = resolve_and_validate_outbound_url(
        raw,
        allow_http=True,
        allow_local=allow_local,
        allow_fake_ip_for_allowlisted=allow_fake_ip,
        allowed_hosts=get_allowed_model_hosts(),
        resolver=socket.getaddrinfo,
    )
    return ok, reason


class LoginRateLimiter:
    """In-memory sliding-window limiter for failed login attempts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, bucket: deque[float], now: float, window_s: int) -> None:
        cutoff = now - max(1, window_s)
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def check_blocked(self, key: str, *, max_attempts: int, window_seconds: int) -> int:
        """Return remaining lockout seconds if blocked, else 0."""
        if max_attempts <= 0:
            return 0
        now = time.monotonic()
        with self._lock:
            bucket = self._failures[key]
            self._prune(bucket, now, window_seconds)
            if len(bucket) >= max_attempts:
                retry_after = int(max(1.0, (bucket[0] + window_seconds) - now))
                return retry_after
        return 0

    def record_failure(self, key: str, *, window_seconds: int) -> int:
        now = time.monotonic()
        with self._lock:
            bucket = self._failures[key]
            self._prune(bucket, now, window_seconds)
            bucket.append(now)
            return len(bucket)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._failures.clear()


login_rate_limiter = LoginRateLimiter()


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
