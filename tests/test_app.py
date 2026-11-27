"""Testes automatizados para persistência, autenticação e API HTTP."""

from http.cookiejar import CookieJar
import json
import os
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, OpenerDirector, Request, build_opener

from app.auth import create_session_token, verify_session_token
from app.config import Config
from app.db import (
    BookNotFoundError,
    BookStore,
    ConflictError,
    ValidationError,
    parse_price_cents,
)
from app.server import create_server


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PriceParsingTests(unittest.TestCase):
    def test_valid_prices(self) -> None:
        self.assertEqual(parse_price_cents("45,00"), 4500)
        self.assertEqual(parse_price_cents("45.90"), 4590)
        self.assertEqual(parse_price_cents("R$ 1.250,75"), 125075)
        self.assertEqual(parse_price_cents(30), 3000)
        self.assertEqual(parse_price_cents("0"), 0)

    def test_invalid_prices(self) -> None:
        for bad in ("", "-10", "abc", "12,345", None, True):
            with self.assertRaises(ValidationError):
                parse_price_cents(bad)


class BookStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.store = BookStore(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_book_lifecycle(self) -> None:
        book = self.store.create_book("Cálculo I", "Stewart", "75,50", "Bom estado")
        self.assertEqual(book["status"], "available")
        self.assertEqual(book["price_cents"], 7550)

        reserved = self.store.reserve_book(book["id"], "Ana Paula", "ana@aluno.br")
        self.assertEqual(reserved["status"], "reserved")
        self.assertEqual(reserved["reserved_by"], "Ana Paula")
        self.assertNotIn("reserved_contact", reserved)

        with self.assertRaises(ConflictError):
            self.store.reserve_book(book["id"], "João")

        cancelled = self.store.cancel_reservation(book["id"])
        self.assertEqual(cancelled["status"], "available")
        self.assertIsNone(cancelled["reserved_by"])
        self.assertIsNone(cancelled["reserved_contact"])

        self.store.reserve_book(book["id"], "Carlos")
        sold = self.store.mark_sold(book["id"])
        self.assertEqual(sold["status"], "sold")
        self.assertEqual(sold["sold_to"], "Carlos")

        with self.assertRaises(ConflictError):
            self.store.mark_sold(book["id"])

        updated = self.store.update_book(book["id"], price="60,00")
        self.assertEqual(updated["price_cents"], 6000)

        self.store.delete_book(book["id"])
        with self.assertRaises(BookNotFoundError):
            self.store.get_book(book["id"])


class AuthTokenTests(unittest.TestCase):
    def test_token_sign_and_expiry(self) -> None:
        cfg = Config(
            host="127.0.0.1",
            port=0,
            db_path=":memory:",
            admin_user="prof",
            admin_password="secret",
            secret_key="chave-super-secreta",
            store_title="Livraria",
            cookie_secure=False,
            session_ttl_seconds=60,
        )
        token = create_session_token(cfg, "prof", now=1000)
        self.assertEqual(verify_session_token(cfg, token, now=1030), "prof")
        self.assertIsNone(verify_session_token(cfg, token, now=1060))
        self.assertIsNone(verify_session_token(cfg, token + "x", now=1030))


class HttpApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "api.db")
        self.cfg = Config(
            host="127.0.0.1",
            port=0,
            db_path=self.db_path,
            admin_user="professor",
            admin_password="senha-segura",
            secret_key="segredo-teste",
            store_title="Livraria Teste",
            cookie_secure=False,
        )
        self.httpd, _ = create_server(self.cfg)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        self.cookies = CookieJar()
        self.opener: OpenerDirector = build_opener(
            HTTPCookieProcessor(self.cookies),
            _NoRedirectHandler(),
        )

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.tmpdir.cleanup()

    def _request(self, method: str, path: str, body=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, resp.headers, raw
        except HTTPError as err:
            with err:
                raw = err.read().decode("utf-8")
                return err.code, err.headers, raw

    def test_end_to_end_flows_and_protection(self) -> None:
        # Página pública e healthcheck
        status, _, _ = self._request("GET", "/")
        self.assertEqual(status, 200)
        status, _, body = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")

        # Bloqueio de path traversal em /static
        status, _, _ = self._request("GET", "/static/../app/config.py")
        self.assertEqual(status, 404)

        # /admin e rotas /api/admin/* protegidos sem login
        status, headers, _ = self._request("GET", "/admin")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("Location"), "/admin/login")

        for method, path, payload in (
            ("GET", "/api/admin/books", None),
            ("POST", "/api/admin/books", {"title": "A", "author": "B", "price": "10"}),
            ("PATCH", "/api/admin/books/1", {"price": "20"}),
            ("POST", "/api/admin/books/1/sell", {}),
            ("POST", "/api/admin/books/1/cancel-reservation", None),
            ("DELETE", "/api/admin/books/1", None),
        ):
            status, _, _ = self._request(method, path, payload)
            self.assertEqual(status, 401, f"Esperado 401 em {method} {path}")

        # Login inválido
        status, _, _ = self._request(
            "POST",
            "/api/auth/login",
            {"username": "professor", "password": "errada"},
        )
        self.assertEqual(status, 401)

        # Login válido
        status, _, _ = self._request(
            "POST",
            "/api/auth/login",
            {"username": "professor", "password": "senha-segura"},
        )
        self.assertEqual(status, 200)

        # /admin acessível autenticado
        status, _, _ = self._request("GET", "/admin")
        self.assertEqual(status, 200)

        # Admin cria livro
        status, _, body = self._request(
            "POST",
            "/api/admin/books",
            {
                "title": "Estruturas de Dados",
                "author": "Cormen",
                "price": "120,00",
                "description": "Capa dura",
            },
        )
        self.assertEqual(status, 201)
        book_id = json.loads(body)["book"]["id"]

        # Admin altera preço
        status, _, body = self._request(
            "PATCH",
            f"/api/admin/books/{book_id}",
            {"price": "95,50"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["book"]["price_cents"], 9550)

        # Aluno reserva o livro
        status, _, body = self._request(
            "POST",
            f"/api/books/{book_id}/reserve",
            {"name": "Lucas Mendes", "contact": "84999998888"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["book"]["status"], "reserved")

        # Segundo aluno não consegue reservar o mesmo livro
        status, _, _ = self._request(
            "POST",
            f"/api/books/{book_id}/reserve",
            {"name": "Outro Aluno"},
        )
        self.assertEqual(status, 409)

        # Vitrine pública não expõe contato do aluno; admin vê contato
        _, _, pub_body = self._request("GET", "/api/books")
        pub_book = json.loads(pub_body)["books"][0]
        self.assertNotIn("reserved_contact", pub_book)
        self.assertEqual(pub_book["reserved_by"], "Lucas Mendes")

        _, _, adm_body = self._request("GET", "/api/admin/books")
        adm_book = json.loads(adm_body)["books"][0]
        self.assertEqual(adm_book["reserved_contact"], "84999998888")

        # Admin cancela reserva
        status, _, body = self._request(
            "POST",
            f"/api/admin/books/{book_id}/cancel-reservation",
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["book"]["status"], "available")

        # Admin marca como vendido
        status, _, body = self._request(
            "POST",
            f"/api/admin/books/{book_id}/sell",
            {"buyer_name": "Mariana"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["book"]["status"], "sold")
        self.assertEqual(json.loads(body)["book"]["sold_to"], "Mariana")

        # Admin apaga livro
        status, _, _ = self._request("DELETE", f"/api/admin/books/{book_id}")
        self.assertEqual(status, 200)

        # Logout bloqueia acesso admin novamente
        status, _, _ = self._request("POST", "/api/auth/logout")
        self.assertEqual(status, 200)
        status, _, _ = self._request("GET", "/api/admin/books")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
