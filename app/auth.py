"""Autenticação de administrador e assinatura de sessão via HMAC-SHA256."""

import base64
import hashlib
import hmac
from http.cookies import SimpleCookie
import json
import time
from typing import Optional

from .config import Config

SESSION_COOKIE_NAME = "livraria_session"


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64_decode(token_part: str) -> bytes:
    padding = "=" * (-len(token_part) % 4)
    return base64.urlsafe_b64decode(token_part + padding)


def verify_credentials(config: Config, username: str, password: str) -> bool:
    """Verifica usuário e senha de administrador em tempo constante."""
    user_ok = hmac.compare_digest(username.strip().encode("utf-8"), config.admin_user.encode("utf-8"))
    pass_ok = hmac.compare_digest(password.encode("utf-8"), config.admin_password.encode("utf-8"))
    return user_ok and pass_ok


def create_session_token(config: Config, username: str, now: Optional[int] = None) -> str:
    """Gera um token assinado contendo usuário e timestamp de expiração."""
    issued_at = int(time.time()) if now is None else int(now)
    payload = {
        "u": username,
        "exp": issued_at + config.session_ttl_seconds,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64_encode(payload_bytes)
    sig = hmac.new(
        config.secret_key.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{payload_b64}.{_b64_encode(sig)}"


def verify_session_token(config: Config, token: str, now: Optional[int] = None) -> Optional[str]:
    """Valida assinatura e expiração do token; retorna o usuário ou None."""
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts

    expected_sig = hmac.new(
        config.secret_key.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        provided_sig = _b64_decode(sig_b64)
    except Exception:
        return None

    if not hmac.compare_digest(provided_sig, expected_sig):
        return None

    try:
        payload = json.loads(_b64_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None

    current_time = int(time.time()) if now is None else int(now)
    exp = payload.get("exp")
    username = payload.get("u")
    if not isinstance(exp, int) or not isinstance(username, str):
        return None
    if current_time >= exp:
        return None
    if not hmac.compare_digest(username.encode("utf-8"), config.admin_user.encode("utf-8")):
        return None
    return username


def extract_session_user(config: Config, cookie_header: Optional[str]) -> Optional[str]:
    """Extrai e valida o cookie de sessão a partir do cabeçalho HTTP Cookie."""
    if not cookie_header:
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header)
    except Exception:
        return None
    morsel = cookie.get(SESSION_COOKIE_NAME)
    if morsel is None:
        return None
    return verify_session_token(config, morsel.value)


def build_session_cookie(config: Config, token: str) -> str:
    """Constrói o cabeçalho Set-Cookie para login."""
    parts = [
        f"{SESSION_COOKIE_NAME}={token}",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
        f"Max-Age={config.session_ttl_seconds}",
    ]
    if config.cookie_secure:
        parts.append("Secure")
    return "; ".join(parts)


def build_logout_cookie(config: Config) -> str:
    """Constrói o cabeçalho Set-Cookie para limpar a sessão."""
    parts = [
        f"{SESSION_COOKIE_NAME}=",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
        "Max-Age=0",
    ]
    if config.cookie_secure:
        parts.append("Secure")
    return "; ".join(parts)
