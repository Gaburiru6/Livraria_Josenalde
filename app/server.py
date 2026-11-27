"""Servidor HTTP e API REST da livraria."""

from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import re
import signal
import sys
import threading
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from .auth import (
    build_logout_cookie,
    build_session_cookie,
    create_session_token,
    extract_session_user,
    verify_credentials,
)
from .config import Config, load_config
from .db import (
    BookNotFoundError,
    BookStore,
    ConflictError,
    ValidationError,
)

STATIC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "static"))
MAX_BODY_BYTES = 65_536

_RESERVE_RE = re.compile(r"^/api/books/(\d+)/reserve$")
_ADMIN_BOOK_RE = re.compile(r"^/api/admin/books/(\d+)$")
_ADMIN_SELL_RE = re.compile(r"^/api/admin/books/(\d+)/sell$")
_ADMIN_CANCEL_RE = re.compile(r"^/api/admin/books/(\d+)/cancel-reservation$")


class LivrariaHandler(BaseHTTPRequestHandler):
    """Handler HTTP para páginas estáticas e API JSON."""

    server_version = "LivrariaHTTP/1.0"

    def __init__(
        self,
        *args: Any,
        config: Config,
        store: BookStore,
        static_dir: str = STATIC_DIR,
        **kwargs: Any,
    ) -> None:
        self.config = config
        self.store = store
        self.static_dir = os.path.abspath(static_dir)
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write(f"[http] {self.address_string()} - {format % args}\n")

    def _current_admin(self) -> Optional[str]:
        return extract_session_user(self.config, self.headers.get("Cookie"))

    def _send_json(
        self,
        status: int,
        payload: Dict[str, Any],
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for key, val in extra_headers.items():
                self.send_header(key, val)
        self.end_headers()
        self.wfile.write(body)

    def _send_redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_file(self, rel_path: str, no_store: bool = False) -> None:
        full_path = os.path.abspath(os.path.join(self.static_dir, rel_path))
        if not full_path.startswith(self.static_dir + os.sep) or not os.path.isfile(full_path):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Arquivo não encontrado."})
            return

        with open(full_path, "rb") as fh:
            content = fh.read()

        mime, _ = mimetypes.guess_type(full_path)
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type = f"{content_type}; charset=utf-8"

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if no_store:
            self.send_header("Cache-Control", "no-store")
        else:
            self.send_header("Cache-Control", "public, max-age=300")
        self.end_headers()
        self.wfile.write(content)

    def _read_json_body(self, allow_empty: bool = False) -> Dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            if allow_empty:
                return {}
            raise ValidationError("Corpo da requisição ausente.")

        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValidationError("Cabeçalho Content-Length inválido.") from exc

        if length < 0 or length > MAX_BODY_BYTES:
            raise ValidationError("Corpo da requisição excede o tamanho permitido.")

        if length == 0:
            if allow_empty:
                return {}
            raise ValidationError("Corpo JSON vazio.")

        raw_bytes = self.rfile.read(length)
        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise ValidationError("JSON inválido.") from exc

        if not isinstance(data, dict):
            raise ValidationError("O corpo JSON deve ser um objeto.")
        return data

    def _require_admin(self) -> Optional[str]:
        user = self._current_admin()
        if not user:
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "Autenticação de administrador necessária."},
            )
            return None
        return user

    def _handle_domain_error(self, exc: Exception) -> None:
        if isinstance(exc, ValidationError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        elif isinstance(exc, BookNotFoundError):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        elif isinstance(exc, ConflictError):
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        else:
            raise exc

    def do_GET(self) -> None:
        path = urlparse(self.path).path

        if path == "/":
            self._send_file("index.html", no_store=True)
            return

        if path == "/admin/login":
            if self._current_admin():
                self._send_redirect("/admin")
            else:
                self._send_file("login.html", no_store=True)
            return

        if path in ("/admin", "/admin/"):
            if not self._current_admin():
                self._send_redirect("/admin/login")
            else:
                self._send_file("admin.html", no_store=True)
            return

        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            if "/" in rel or "\\" in rel or not rel:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Arquivo não encontrado."})
                return
            self._send_file(rel, no_store=False)
            return

        if path == "/health":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if path == "/api/config":
            self._send_json(HTTPStatus.OK, {"store_title": self.config.store_title})
            return

        if path == "/api/books":
            books = self.store.list_books(include_admin_fields=False)
            self._send_json(HTTPStatus.OK, {"books": books})
            return

        if path == "/api/auth/me":
            user = self._require_admin()
            if user:
                self._send_json(HTTPStatus.OK, {"authenticated": True, "username": user})
            return

        if path == "/api/admin/books":
            if not self._require_admin():
                return
            books = self.store.list_books(include_admin_fields=True)
            self._send_json(HTTPStatus.OK, {"books": books})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Rota não encontrada."})

    def do_POST(self) -> None:
        path = urlparse(self.path).path

        if path == "/api/auth/login":
            try:
                body = self._read_json_body()
            except ValidationError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            username = body.get("username")
            password = body.get("password")
            if not isinstance(username, str) or not isinstance(password, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Usuário e senha são obrigatórios."},
                )
                return

            if not verify_credentials(self.config, username, password):
                self._send_json(
                    HTTPStatus.UNAUTHORIZED,
                    {"error": "Usuário ou senha inválidos."},
                )
                return

            token = create_session_token(self.config, self.config.admin_user)
            self._send_json(
                HTTPStatus.OK,
                {"authenticated": True, "username": self.config.admin_user},
                extra_headers={"Set-Cookie": build_session_cookie(self.config, token)},
            )
            return

        if path == "/api/auth/logout":
            self._send_json(
                HTTPStatus.OK,
                {"authenticated": False},
                extra_headers={"Set-Cookie": build_logout_cookie(self.config)},
            )
            return

        reserve_match = _RESERVE_RE.match(path)
        if reserve_match:
            book_id = int(reserve_match.group(1))
            try:
                body = self._read_json_body()
                book = self.store.reserve_book(
                    book_id=book_id,
                    student_name=body.get("name"),
                    contact=body.get("contact", ""),
                )
            except (ValidationError, BookNotFoundError, ConflictError) as exc:
                self._handle_domain_error(exc)
                return
            self._send_json(HTTPStatus.OK, {"book": book})
            return

        if path == "/api/admin/books":
            if not self._require_admin():
                return
            try:
                body = self._read_json_body()
                book = self.store.create_book(
                    title=body.get("title"),
                    author=body.get("author"),
                    price=body.get("price"),
                    description=body.get("description", ""),
                )
            except (ValidationError, BookNotFoundError, ConflictError) as exc:
                self._handle_domain_error(exc)
                return
            self._send_json(HTTPStatus.CREATED, {"book": book})
            return

        sell_match = _ADMIN_SELL_RE.match(path)
        if sell_match:
            if not self._require_admin():
                return
            book_id = int(sell_match.group(1))
            try:
                body = self._read_json_body(allow_empty=True)
                book = self.store.mark_sold(
                    book_id=book_id,
                    buyer_name=body.get("buyer_name"),
                )
            except (ValidationError, BookNotFoundError, ConflictError) as exc:
                self._handle_domain_error(exc)
                return
            self._send_json(HTTPStatus.OK, {"book": book})
            return

        cancel_match = _ADMIN_CANCEL_RE.match(path)
        if cancel_match:
            if not self._require_admin():
                return
            book_id = int(cancel_match.group(1))
            try:
                book = self.store.cancel_reservation(book_id=book_id)
            except (ValidationError, BookNotFoundError, ConflictError) as exc:
                self._handle_domain_error(exc)
                return
            self._send_json(HTTPStatus.OK, {"book": book})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Rota não encontrada."})

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path
        book_match = _ADMIN_BOOK_RE.match(path)
        if not book_match:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Rota não encontrada."})
            return

        if not self._require_admin():
            return

        book_id = int(book_match.group(1))
        try:
            body = self._read_json_body()
            book = self.store.update_book(
                book_id=book_id,
                title=body["title"] if "title" in body else None,
                author=body["author"] if "author" in body else None,
                price=body["price"] if "price" in body else None,
                description=body["description"] if "description" in body else None,
            )
        except (ValidationError, BookNotFoundError, ConflictError) as exc:
            self._handle_domain_error(exc)
            return

        self._send_json(HTTPStatus.OK, {"book": book})

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        book_match = _ADMIN_BOOK_RE.match(path)
        if not book_match:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Rota não encontrada."})
            return

        if not self._require_admin():
            return

        book_id = int(book_match.group(1))
        try:
            self.store.delete_book(book_id=book_id)
        except (ValidationError, BookNotFoundError, ConflictError) as exc:
            self._handle_domain_error(exc)
            return

        self._send_json(HTTPStatus.OK, {"deleted": True})


def create_server(config: Config, store: Optional[BookStore] = None) -> Tuple[ThreadingHTTPServer, BookStore]:
    """Cria a instância de ThreadingHTTPServer configurada."""
    book_store = store or BookStore(config.db_path)
    handler = partial(LivrariaHandler, config=config, store=book_store)
    httpd = ThreadingHTTPServer((config.host, config.port), handler)
    httpd.daemon_threads = True
    return httpd, book_store


def main() -> None:
    config = load_config()
    httpd, _ = create_server(config)

    def _shutdown(_signum: int, _frame: Any) -> None:
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(
        f"Servidor iniciado em http://{config.host}:{config.port} (DB: {config.db_path})\n"
    )
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
