"""Общие хелперы для GreenMail MTA (docker-compose-test.yaml, сервис greenmail-test).

GreenMail — реальный почтовый сервер (SMTP :33025, IMAPS :33993, HTTP API :38080).
TLS: образ содержит фиксированный self-signed cert (один и тот же на каждом
boot), его PEM закоммичен в tests/certs/greenmail-test-ca.pem — поэтому
цепочка верифицируется по-настоящему; hostname-check выключен, потому что
CN сертификата не содержит localhost.

Порты выставлены наружу на 127.0.0.1 — granian/воркеры тест-стека ходят
прямо по хостовым портам, как настоящие клиенты MTA.
"""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from email.header import decode_header
from email.message import EmailMessage
from pathlib import Path

import aioimaplib
import aiosmtplib
from httpx2 import AsyncClient

from core.mail.transport.imap_connection import close_imap

GREENMAIL_IMAP_HOST = "127.0.0.1"
GREENMAIL_IMAP_PORT = 33993
GREENMAIL_SMTP_HOST = "127.0.0.1"
GREENMAIL_SMTP_PORT = 33025
GREENMAIL_API_BASE = "http://localhost:38080"
GREENMAIL_MAIL_DOMAIN = "gm.test"
GREENMAIL_CA_FILE = (
    Path(__file__).resolve().parents[2] / "certs" / "greenmail-test-ca.pem"
)


def greenmail_ssl_context() -> ssl.SSLContext:
    """Тот же контекст, что MailService строит из MAIL__TLS__* в тест-стеке."""
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=str(GREENMAIL_CA_FILE))
    context.check_hostname = False
    return context


async def greenmail_create_user(email: str, password: str) -> None:
    """Стек уже проверил готовность MTA. Существующий адрес нарушает изоляцию."""
    async with AsyncClient(base_url=GREENMAIL_API_BASE, timeout=10.0) as http:
        created = await http.post(
            "/api/user", json={"email": email, "login": email, "password": password},
        )
        _ = created.raise_for_status()


@asynccontextmanager
async def imap_folder(
    email: str, password: str, folder: str,
) -> AsyncIterator[aioimaplib.IMAP4_SSL]:
    """Одна независимая сессия на проверку, включая ожидание и чтение."""
    client = aioimaplib.IMAP4_SSL(
        host=GREENMAIL_IMAP_HOST,
        port=GREENMAIL_IMAP_PORT,
        ssl_context=greenmail_ssl_context(),
    )
    await client.wait_hello_from_server()
    try:
        response = await client.login(email, password)
        assert response.result == "OK", f"IMAP login {email}: {response}"
        selected = await client.select(folder)
        assert selected.result == "OK", f"SELECT {folder}: {selected}"
        yield client
    finally:
        await close_imap(client)


def _decode_subject(raw_header: bytes) -> str:
    """Раскодирует encoded-word Subject (=?utf-8?b?...?=) в текст."""
    fragments: list[tuple[bytes | str, str | None]] = decode_header(
        raw_header.decode("utf-8", errors="replace")
    )
    return "".join(
        part.decode(charset or "utf-8", errors="replace")
        if isinstance(part, bytes)
        else part
        for part, charset in fragments
    )


def _search_uids(lines: list[bytes | str]) -> list[bytes]:
    if not lines or not lines[0]:
        return []
    return [token for token in lines[0].split() if isinstance(token, bytes) and token.isdigit()]


async def _subject_by_uid(
    client: aioimaplib.IMAP4_SSL, uids: list[bytes]
) -> dict[bytes, str]:
    """SUBJECT каждого UID, декодированный локально — не зависит от SEARCH-диалекта MTA."""
    subjects: dict[bytes, str] = {}
    for uid in uids:
        fetched = await client.uid(
            "fetch", uid.decode(), "(BODY.PEEK[HEADER.FIELDS (SUBJECT)])"
        )
        assert fetched.result == "OK", fetched
        for line in fetched.lines:
            if isinstance(line, (bytes, bytearray)) and b"Subject:" in line:
                subjects[uid] = _decode_subject(line.split(b"Subject:", 1)[1].strip())
                break
    return subjects


async def _matching_uids(
    client: aioimaplib.IMAP4_SSL, subject: str | None, timeout: float | None,
) -> list[bytes]:
    """Без срока — один снимок. GreenMail не ищет encoded-word через SEARCH SUBJECT."""
    async with asyncio.timeout(timeout):
        while True:
            found = await client.uid_search("ALL")
            assert found.result == "OK", found
            uids = _search_uids(found.lines)
            if subject is not None:
                subjects = await _subject_by_uid(client, uids)
                uids = [uid for uid, value in subjects.items() if subject in value]
            if uids or timeout is None:
                return uids


async def imap_uids(
    email: str, password: str, *, folder: str, subject: str | None = None,
    timeout: float | None = None,
) -> list[bytes]:
    async with imap_folder(email, password, folder) as client:
        return await _matching_uids(client, subject, timeout)


async def imap_fetch_raw(
    email: str, password: str, *, folder: str, subject: str | None = None,
    timeout: float | None = None,
) -> bytes:
    """Ровно одно подходящее письмо, без служебных строк IMAP и изменения флагов."""
    async with imap_folder(email, password, folder) as client:
        uids = await _matching_uids(client, subject, timeout)
        assert len(uids) == 1, f"{folder}: ожидалось одно письмо, получены UID {uids}"
        fetched = await client.uid("fetch", uids[0].decode(), "(BODY.PEEK[])")
        assert fetched.result == "OK", fetched
        payload = fetched.lines[1]
        assert isinstance(payload, (bytes, bytearray))
        return bytes(payload)


async def smtp_deliver(
    *,
    to_address: str,
    from_address: str,
    subject: str,
    body: str,
) -> None:
    """Внешнее входящее письмо: реальный SMTP-клиент → MTA → INBOX пользователя."""
    message = EmailMessage()
    message["From"] = from_address
    message["To"] = to_address
    message["Subject"] = subject
    message["Message-ID"] = f"<inbound-{subject}@external>"
    message.set_content(body)
    smtp = aiosmtplib.SMTP(
        hostname=GREENMAIL_SMTP_HOST, port=GREENMAIL_SMTP_PORT, use_tls=False
    )
    _ = await smtp.connect()
    try:
        _ = await smtp.send_message(message)
    finally:
        _ = await smtp.quit()
