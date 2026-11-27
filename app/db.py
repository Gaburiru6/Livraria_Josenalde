"""Camada de persistência SQLite e regras de negócio da livraria."""

from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional


class ValidationError(ValueError):
    """Erro de validação de dados de entrada."""


class BookNotFoundError(LookupError):
    """Livro não encontrado."""


class ConflictError(RuntimeError):
    """Conflito de estado na operação (ex.: livro já reservado ou vendido)."""


_PRICE_RE = re.compile(r"^\d+(?:\.\d{1,2})?$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_price_cents(raw_price: Any) -> int:
    """Converte preço (número ou string em R$) para centavos inteiros positivos."""
    if isinstance(raw_price, bool) or raw_price is None:
        raise ValidationError("Informe um preço válido.")

    if isinstance(raw_price, int):
        cents = raw_price * 100
        if cents < 0 or cents > 100_000_000:
            raise ValidationError("Preço fora do intervalo permitido.")
        return cents

    text = str(raw_price).strip()
    text = text.replace("R$", "").replace("r$", "").replace(" ", "")
    if not text:
        raise ValidationError("Informe um preço válido.")

    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")

    if not _PRICE_RE.match(text):
        raise ValidationError("Formato de preço inválido. Use valores como 45,00 ou 45.00.")

    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise ValidationError("Formato de preço inválido.") from exc

    cents = int((dec * 100).to_integral_exact())
    if cents < 0 or cents > 100_000_000:
        raise ValidationError("Preço fora do intervalo permitido.")
    return cents


def _clean_required_text(value: Any, field_label: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{field_label} é obrigatório.")
    cleaned = " ".join(value.strip().split())
    if not cleaned:
        raise ValidationError(f"{field_label} é obrigatório.")
    if len(cleaned) > max_len:
        raise ValidationError(f"{field_label} deve ter no máximo {max_len} caracteres.")
    return cleaned


def _clean_optional_text(value: Any, field_label: str, max_len: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError(f"{field_label} inválido.")
    cleaned = " ".join(value.strip().split())
    if len(cleaned) > max_len:
        raise ValidationError(f"{field_label} deve ter no máximo {max_len} caracteres.")
    return cleaned


def _row_to_dict(row: sqlite3.Row, include_admin_fields: bool) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "id": row["id"],
        "title": row["title"],
        "author": row["author"],
        "description": row["description"],
        "price_cents": row["price_cents"],
        "status": row["status"],
        "reserved_by": row["reserved_by"],
        "reserved_at": row["reserved_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_admin_fields:
        data["reserved_contact"] = row["reserved_contact"]
        data["sold_to"] = row["sold_to"]
        data["sold_at"] = row["sold_at"]
    return data


class BookStore:
    """Repositório SQLite com operações transacionais seguras para concorrência."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    author TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
                    status TEXT NOT NULL DEFAULT 'available'
                        CHECK (status IN ('available', 'reserved', 'sold')),
                    reserved_by TEXT,
                    reserved_contact TEXT,
                    reserved_at TEXT,
                    sold_to TEXT,
                    sold_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_books_status ON books (status)"
            )

    def list_books(self, include_admin_fields: bool = False) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM books
                ORDER BY
                    CASE status
                        WHEN 'available' THEN 0
                        WHEN 'reserved' THEN 1
                        ELSE 2
                    END,
                    id DESC
                """
            ).fetchall()
        return [_row_to_dict(row, include_admin_fields=include_admin_fields) for row in rows]

    def get_book(self, book_id: int, include_admin_fields: bool = False) -> Dict[str, Any]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if row is None:
            raise BookNotFoundError("Livro não encontrado.")
        return _row_to_dict(row, include_admin_fields=include_admin_fields)

    def create_book(
        self,
        title: Any,
        author: Any,
        price: Any,
        description: Any = "",
    ) -> Dict[str, Any]:
        clean_title = _clean_required_text(title, "Título", 200)
        clean_author = _clean_required_text(author, "Autor", 150)
        clean_desc = _clean_optional_text(description, "Descrição", 500)
        price_cents = parse_price_cents(price)
        now = _utc_now_iso()

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO books (
                        title, author, description, price_cents, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'available', ?, ?)
                    """,
                    (clean_title, clean_author, clean_desc, price_cents, now, now),
                )
                book_id = cursor.lastrowid
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return _row_to_dict(row, include_admin_fields=True)

    def update_book(
        self,
        book_id: int,
        title: Any = None,
        author: Any = None,
        price: Any = None,
        description: Any = None,
    ) -> Dict[str, Any]:
        updates: List[str] = []
        params: List[Any] = []

        if title is not None:
            updates.append("title = ?")
            params.append(_clean_required_text(title, "Título", 200))
        if author is not None:
            updates.append("author = ?")
            params.append(_clean_required_text(author, "Autor", 150))
        if description is not None:
            updates.append("description = ?")
            params.append(_clean_optional_text(description, "Descrição", 500))
        if price is not None:
            updates.append("price_cents = ?")
            params.append(parse_price_cents(price))

        if not updates:
            raise ValidationError("Nenhum campo informado para atualização.")

        updates.append("updated_at = ?")
        params.append(_utc_now_iso())
        params.append(book_id)

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    f"UPDATE books SET {', '.join(updates)} WHERE id = ?",
                    params,
                )
                if cursor.rowcount == 0:
                    raise BookNotFoundError("Livro não encontrado.")
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return _row_to_dict(row, include_admin_fields=True)

    def reserve_book(
        self,
        book_id: int,
        student_name: Any,
        contact: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _clean_required_text(student_name, "Nome do aluno", 120)
        clean_contact = _clean_optional_text(contact, "Contato", 120)
        now = _utc_now_iso()

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    """
                    UPDATE books
                    SET status = 'reserved',
                        reserved_by = ?,
                        reserved_contact = ?,
                        reserved_at = ?,
                        updated_at = ?
                    WHERE id = ? AND status = 'available'
                    """,
                    (clean_name, clean_contact or None, now, now, book_id),
                )
                if cursor.rowcount == 0:
                    existing = conn.execute(
                        "SELECT status FROM books WHERE id = ?", (book_id,)
                    ).fetchone()
                    if existing is None:
                        raise BookNotFoundError("Livro não encontrado.")
                    if existing["status"] == "reserved":
                        raise ConflictError("Este livro já foi reservado por outro aluno.")
                    raise ConflictError("Este livro já foi vendido.")

                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return _row_to_dict(row, include_admin_fields=False)

    def cancel_reservation(self, book_id: int) -> Dict[str, Any]:
        """Cancela a reserva (ou reabre venda) retornando o livro para disponível."""
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT status FROM books WHERE id = ?", (book_id,)
                ).fetchone()
                if existing is None:
                    raise BookNotFoundError("Livro não encontrado.")
                if existing["status"] == "available":
                    raise ConflictError("Este livro já está disponível.")

                conn.execute(
                    """
                    UPDATE books
                    SET status = 'available',
                        reserved_by = NULL,
                        reserved_contact = NULL,
                        reserved_at = NULL,
                        sold_to = NULL,
                        sold_at = NULL,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now, book_id),
                )
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return _row_to_dict(row, include_admin_fields=True)

    def mark_sold(self, book_id: int, buyer_name: Any = None) -> Dict[str, Any]:
        """Marca o livro como vendido, aproveitando o nome do reservante se houver."""
        clean_buyer = _clean_optional_text(buyer_name, "Comprador", 120)
        now = _utc_now_iso()

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT status, reserved_by FROM books WHERE id = ?", (book_id,)
                ).fetchone()
                if existing is None:
                    raise BookNotFoundError("Livro não encontrado.")
                if existing["status"] == "sold":
                    raise ConflictError("Este livro já está marcado como vendido.")

                final_buyer = clean_buyer or existing["reserved_by"] or None
                conn.execute(
                    """
                    UPDATE books
                    SET status = 'sold',
                        sold_to = ?,
                        sold_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (final_buyer, now, now, book_id),
                )
                row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return _row_to_dict(row, include_admin_fields=True)

    def delete_book(self, book_id: int) -> None:
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
                if cursor.rowcount == 0:
                    raise BookNotFoundError("Livro não encontrado.")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
