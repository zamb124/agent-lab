"""Linnex public OAuth client. Only an opaque local reference goes into the profile."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import sys
import time
import webbrowser
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2
from filelock import FileLock, Timeout
from keyring.errors import KeyringError
from pydantic import BaseModel, Field, ValidationError

from platform_sdk._transport import LOGIN_SCOPE, OAUTH_PATH, RESOURCE_PATH
from platform_sdk.errors import EXIT_AUTH, PlatformCliError, usage_error


class _Client(BaseModel):
    client_id: str = Field(min_length=1)


class _Token(BaseModel):
    access_token: str = Field(min_length=1, repr=False)
    refresh_token: str = Field(min_length=1, repr=False)
    expires_in: int = Field(gt=0)
    token_type: str = Field(pattern="^Bearer$")


class Login(_Client):
    token: _Token = Field(repr=False)
    expires: float


def _error(detail: str) -> PlatformCliError:
    return PlatformCliError(error_code="oauth_login", error_detail=detail, exit_code=EXIT_AUTH)


def is_loopback(host: str) -> bool:
    return urlsplit(host).hostname in {"localhost", "127.0.0.1", "::1"}


def origin(host: str) -> str:
    candidate = host.strip().rstrip("/")
    if "://" not in candidate:
        candidate = "https://" + candidate
    try:
        parts = urlsplit(candidate)
        local = is_loopback(candidate)
        if (
            not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.path
            or parts.query
            or parts.fragment
            or "\\" in candidate
            or parts.scheme != "https"
            and not (parts.scheme == "http" and local)
            or parts.port == 0
        ):
            raise ValueError
        return str(httpx2.URL(candidate)).rstrip("/")
    except ValueError, httpx2.InvalidURL:
        raise usage_error("Expected a company HTTPS origin or loopback address") from None


class CredentialStore(Protocol):
    def get_password(self, service: str, account: str, /) -> object: ...
    def set_password(self, service: str, account: str, data: str, /) -> None: ...
    def delete_password(self, service: str, account: str, /) -> None: ...


def vault() -> CredentialStore:
    try:
        if sys.platform == "darwin":
            from keyring.backends.macOS import Keyring

            return Keyring()
        if sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring

            return WinVaultKeyring()
        from keyring.backends.SecretService import Keyring as SecretService

        return SecretService()
    except ImportError, RuntimeError, KeyringError:
        raise _error(
            "System credential store unavailable. For CI set PLATFORM_HOST and PLATFORM_API_KEY."
        ) from None


def vault_service(host: str) -> str:
    return "platform-sdk/" + origin(host)


def store(backend: CredentialStore, host: str, account: str, login: Login) -> None:
    try:
        backend.set_password(vault_service(host), account, login.model_dump_json())
    except KeyringError, OSError, RuntimeError:
        raise _error("Cannot save sign-in. Unlock the system credential store.") from None


def _tokens(response: httpx2.Response, client_id: str) -> Login:
    _ = response.raise_for_status()
    token = _Token.model_validate_json(response.content)
    return Login(client_id=client_id, token=token, expires=time.time() + token.expires_in)


def _saved_login(backend: CredentialStore, host: str, account: str) -> Login:
    raw = backend.get_password(vault_service(host), account)
    if not isinstance(raw, str) or not raw:
        raise _error("No credentials in the system store. Run platform login again.")
    return Login.model_validate_json(raw)


def revoke(backend: CredentialStore, host: str, account: str, directory: Path) -> None:
    """Serialize revocation with refresh and retain the profile on a transport error."""
    host = origin(host)
    try:
        with FileLock(directory / ".oauth.lock", timeout=35):
            login = _saved_login(backend, host, account)
            response = httpx2.post(
                host + OAUTH_PATH + "/revoke",
                data={"client_id": login.client_id, "token": login.token.refresh_token},
                trust_env=not is_loopback(host),
                timeout=20,
                follow_redirects=False,
            )
            _ = response.raise_for_status()
            backend.delete_password(vault_service(host), account)
    except KeyringError, OSError, Timeout, ValidationError, RuntimeError, httpx2.HTTPError:
        raise _error(
            "Sign-out incomplete. Retry or revoke access from the connections page."
        ) from None


def access_token(backend: CredentialStore, host: str, account: str, directory: Path) -> str:
    """Refresh once across simultaneous CLI processes. Never retry a consumed refresh token."""
    host = origin(host)
    try:
        with FileLock(directory / ".oauth.lock", timeout=35):
            login = _saved_login(backend, host, account)
            if login.expires <= time.time() + 45:
                response = httpx2.post(
                    host + OAUTH_PATH + "/token",
                    data={
                        "grant_type": "refresh_token",
                        "client_id": login.client_id,
                        "refresh_token": login.token.refresh_token,
                        "resource": host + RESOURCE_PATH,
                    },
                    trust_env=not is_loopback(host),
                    timeout=20,
                    follow_redirects=False,
                )
                login = _tokens(response, login.client_id)
                store(backend, host, account, login)
            return login.token.access_token
    except KeyringError, OSError, Timeout, ValidationError, RuntimeError, httpx2.HTTPError:
        raise _error(
            "Cannot refresh access. Check your connection and run platform login again."
        ) from None


async def _browser(url: str) -> None:
    if not await asyncio.to_thread(webbrowser.open, url):
        raise _error("Cannot open a browser on this device.")


async def authorize(host: str, *, no_browser: bool = False) -> Login:
    host = origin(host)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    path = "/callback/" + secrets.token_urlsafe(16)
    pending: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    async def callback(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(5):
                headers = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
                method, address, _ = headers[0].split()
                request = urlsplit(address)
                fields = parse_qs(request.query, max_num_fields=8, keep_blank_values=True)
                hosts = [line[5:].strip() for line in headers if line.lower().startswith("host:")]
                ok = (
                    method == "GET"
                    and hosts == [authority]
                    and not request.netloc
                    and not request.scheme
                    and request.path == path
                    and not pending.done()
                    and fields.get("iss") == [host]
                    and fields.get("state") == [state]
                    and all(len(values) == 1 for values in fields.values())
                )
                if ok:
                    pending.set_result("" if "error" in fields else fields.get("code", [""])[0])
                status = "200 OK" if ok else "400 Bad Request"
                msg = (
                    "Return to the terminal. You can close this tab." if ok else "Invalid callback."
                )
                writer.write(
                    (
                        f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nCache-Control: no-store\r\n"
                        + "Referrer-Policy: no-referrer\r\nConnection: close\r\n\r\n"
                        + msg
                    ).encode()
                )
                await writer.drain()
        except (
            ValueError,
            TimeoutError,
            OSError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            pass
        finally:
            writer.close()

    try:
        async with (
            asyncio.timeout(300),
            httpx2.AsyncClient(
                base_url=host, timeout=20, trust_env=not is_loopback(host), follow_redirects=False
            ) as http,
        ):
            server = await asyncio.start_server(
                callback, "127.0.0.1", 0, limit=16384, start_serving=False
            )
            async with server:
                authority = f"127.0.0.1:{server.sockets[0].getsockname()[1]}"
                redirect = "http://" + authority + path
                await server.start_serving()
                response = await http.post(
                    OAUTH_PATH + "/register",
                    json={
                        "client_name": "Platform CLI",
                        "redirect_uris": [redirect],
                        "grant_types": ["authorization_code", "refresh_token"],
                        "token_endpoint_auth_method": "none",
                    },
                )
                _ = response.raise_for_status()
                client = _Client.model_validate_json(response.content)
                common = {
                    "client_id": client.client_id,
                    "resource": host + RESOURCE_PATH,
                    "redirect_uri": redirect,
                }
                query = urlencode(
                    {
                        **common,
                        "response_type": "code",
                        "state": state,
                        "scope": LOGIN_SCOPE,
                        "code_challenge": challenge,
                        "code_challenge_method": "S256",
                    }
                )
                url = host + OAUTH_PATH + "/authorize?" + query
                if no_browser:
                    _ = sys.stderr.write(url + "\n")
                    _ = sys.stderr.flush()
                else:
                    await _browser(url)
                code = await pending
            if not code:
                raise _error("Access not granted.")
            response = await http.post(
                OAUTH_PATH + "/token",
                data={
                    **common,
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": verifier,
                },
            )
            return _tokens(response, client.client_id)
    except ValidationError, OSError, httpx2.HTTPError, TimeoutError:
        raise _error("Sign-in did not complete. Check the company address and retry.") from None
