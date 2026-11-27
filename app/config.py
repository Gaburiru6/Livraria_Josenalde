"""Configuração da aplicação carregada de variáveis de ambiente."""

from dataclasses import dataclass
import os
import secrets


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    db_path: str
    admin_user: str
    admin_password: str
    secret_key: str
    store_title: str
    cookie_secure: bool
    session_ttl_seconds: int = 43200  # 12 horas


def load_config() -> Config:
    """Lê as variáveis de ambiente e retorna uma instância de Config."""
    secret_key = os.environ.get("SECRET_KEY", "").strip()
    if not secret_key:
        secret_key = secrets.token_hex(32)

    port_raw = os.environ.get("PORT", "8000").strip()
    port = int(port_raw) if port_raw else 8000

    cookie_secure = os.environ.get("COOKIE_SECURE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }

    return Config(
        host=os.environ.get("HOST", "0.0.0.0").strip() or "0.0.0.0",
        port=port,
        db_path=os.environ.get("DB_PATH", "/app/data/livraria.db").strip()
        or "/app/data/livraria.db",
        admin_user=os.environ.get("ADMIN_USER", "professor").strip() or "professor",
        admin_password=os.environ.get("ADMIN_PASSWORD", "admin123"),
        secret_key=secret_key,
        store_title=os.environ.get("STORE_TITLE", "Livraria do Prof. Josenalde").strip()
        or "Livraria do Prof. Josenalde",
        cookie_secure=cookie_secure,
    )
