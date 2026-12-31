"""Реальный mTLS со сгенерированным контейнером и тестовый сервер Сбер ID."""

import base64
import hashlib
import ssl
from datetime import timedelta
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12

from core.config import get_settings
from core.identity.providers.sber import CALLBACK, SberProvider
from core.models.identity_models import AuthProvider, AuthSession, UserProviderRecord
from core.utils.time import utcnow


def _tls(tmp_path: Path) -> tuple[ssl.SSLContext, str]:
    now = utcnow()
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Sber ID test CA")])

    def issue(name, key, *, ca=False):
        return (
            x509.CertificateBuilder().subject_name(name).issuer_name(ca_name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, ca, ca, None, None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), critical=False)
            .sign(ca_key, hashes.SHA256())
        )

    root = issue(ca_name, ca_key, ca=True)
    server_key = ec.generate_private_key(ec.SECP256R1())
    client_key = ec.generate_private_key(ec.SECP256R1())
    server = issue(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Server")]), server_key)
    client = issue(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Partner")]), client_key)
    encoding = serialization.Encoding.PEM
    pem = tmp_path / "test-server.pem"
    pem.write_bytes(server.public_bytes(encoding) + server_key.private_bytes(
        encoding, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)
    ctx.load_verify_locations(cadata=root.public_bytes(encoding).decode())
    ctx.verify_mode = ssl.CERT_REQUIRED
    bundle = pkcs12.serialize_key_and_certificates(
        b"test", client_key, client, [root], serialization.BestAvailableEncryption(b"test-pass"),
    )
    return ctx, base64.b64encode(bundle).decode()


@pytest.mark.asyncio
async def test_sber_login(frontend_client, frontend_di, unique_id, tmp_path):
    ctx, bundle = _tls(tmp_path)
    auth = frontend_di.auth_service
    providers = get_settings().auth.providers
    original = providers["sber"]
    env = get_settings().server.env
    access = "opaque-" + "x" * 512
    attempts = []
    completed = []
    query = {}
    case = ""

    async def exchange(request):
        form = await request.post()
        assert len(request.headers["RqUID"]) == 32
        assert form["grant_type"] == "authorization_code"
        assert form["code"] == unique_id and form["redirect_uri"] == CALLBACK
        assert form["client_id"] == unique_id and form["client_secret"] == "test-secret"
        proof = hashlib.sha256(form["code_verifier"].encode()).digest()
        assert query["code_challenge"] == [base64.urlsafe_b64encode(proof).decode().rstrip("=")]
        attempts.append(case)
        now = int(utcnow().timestamp())
        claims = {
            "iat": now, "exp": now + 60, "nonce": query["nonce"][0], "aud": unique_id,
            "iss": "id.sber.ru", "sub": unique_id,
        }
        if case in {"nonce", "aud", "iss"}:
            claims[case] = "wrong"
        if case == "expired":
            claims["exp"] = now - 1
        if case == "error":
            return web.json_response({"error": "test-secret"}, status=401)
        token = jwt.encode(claims, key=None, algorithm="none")
        return web.json_response({"access_token": access, "id_token": token, "refresh_token": access})

    async def profile(request):
        assert request.headers["Authorization"] == f"Bearer {access}"
        assert len(request.headers["x-introspect-rquid"]) == 32
        return web.json_response({"sub": "other" if case == "mismatch" else unique_id,
                                  "email": "existing@example.org", "given_name": "Лишнее"})

    async def confirm(request):
        assert request.headers["Authorization"] == f"Bearer {access}"
        assert len(request.headers["RqUID"]) == 32
        completed.append(case)
        return web.Response(status=204)

    app = web.Application()
    app.router.add_post("/token", exchange)
    app.router.add_get("/userinfo", profile)
    app.router.add_get("/api/v2/auth/completed", confirm)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=ctx).start()
        host = f"https://127.0.0.1:{runner.addresses[0][1]}"
        config = original.model_copy(update={
            "client_id": unique_id, "client_secret": "test-secret", "sber_p12_base64": bundle,
            "sber_p12_password": "test-pass", "token_url": host + "/token", "userinfo_url": host + "/userinfo",
        })
        for missing in ("client_id", "client_secret", "sber_p12_password", "sber_p12_base64"):
            assert not SberProvider(config.model_copy(update={missing: None})).validate_config()
        for invalid in (
            {"scope": "openid name"}, {"auth_url": "https://example.org"},
            {"token_url": "https://["}, {"userinfo_url": "http://example.org"},
            {"sber_p12_base64": "broken!"}, {"client_secret": " "},
        ):
            assert not SberProvider(config.model_copy(update=invalid)).validate_config()
        providers["sber"] = config.model_copy(update={"sber_p12_password": "wrong"})
        auth.reinitialize_providers()
        start_url = "/frontend/api/auth/login/sber"
        assert (await frontend_client.get(start_url)).status_code == 403
        providers["sber"] = config
        auth.reinitialize_providers()
        provider = auth.get_provider(AuthProvider.SBER)
        assert isinstance(provider, SberProvider)
        listed = await frontend_client.get("/frontend/api/auth/providers")
        assert "sber" in {item["name"] for item in listed.json()["providers"]}
        for domain in ("agents-lab.ru", "unknown.example"):
            denied = await frontend_client.get(start_url, headers={"host": domain})
            assert denied.status_code in (400, 403)
        assert (await frontend_client.get(start_url, params={"redirect_uri": "https://example.org"})).status_code == 400
        await UserProviderRecord.set(UserProviderRecord(
            user_provider_id=f"yandex:{unique_id}", user_id=f"test_{unique_id}", provider_user_id=unique_id,
            provider_name=AuthProvider.YANDEX, email="existing@example.org",
        ))
        ids = set()
        verifier = "c" * 64
        states = set()
        for case in ("error", "nonce", "aud", "iss", "expired", "mismatch", "web", "mobile"):
            params = {"return_path": "/join?c=abc"}
            if case == "mobile":
                params.update(mobile_app="io.linnex.app", challenge=hashlib.sha256(verifier.encode()).hexdigest())
            start = await frontend_client.get(start_url, params=params)
            assert start.status_code == 200
            url = urlsplit(start.json()["auth_url"])
            assert (url.scheme, url.netloc, url.path) == ("https", "id.sber.ru", "/CSAFront/oidc/authorize.do")
            query = parse_qs(url.query)
            assert query["scope"] == ["openid"] and query["redirect_uri"] == [CALLBACK]
            assert query["code_challenge_method"] == ["S256"]
            assert "client_secret" not in query and "code_verifier" not in query
            state = query["state"][0]
            assert state != query["nonce"][0] and state not in states
            states.add(state)
            cb = {"code": unique_id, "state": state}
            if case in {"web", "mobile"}:
                get_settings().server.env = "production"
            response = await frontend_client.get(CALLBACK, params=cb, follow_redirects=False)
            if case not in {"web", "mobile"}:
                assert response.status_code == 400 and "test-secret" not in response.text
                assert not completed and "session_id" not in response.cookies
                assert await UserProviderRecord.by_provider_and_provider_user_id(AuthProvider.SBER, unique_id) is None
                continue
            assert response.status_code == 303
            if case == "mobile":
                ticket, = parse_qs(urlsplit(response.headers["location"]).query)["ticket"]
                response = await frontend_client.post(
                    "/frontend/api/auth/login/mobile/complete", json={"ticket": ticket, "verifier": verifier}
                )
                assert response.status_code == 200
                assert response.json() == {"redirect_url": "https://linnex.io/join?c=abc"}
            else:
                assert response.headers["location"] == "https://linnex.io/join?c=abc"
            session = await AuthSession.get(response.cookies["session_id"])
            assert session and session.provider == AuthProvider.SBER
            assert session.access_token is None and session.refresh_token is None
            ids.add(session.user_id)
            assert (await frontend_client.get(CALLBACK, params=cb, follow_redirects=False)).status_code == 400
        binding = await UserProviderRecord.by_provider_and_provider_user_id(AuthProvider.SBER, unique_id)
        assert binding and ids == {binding.user_id} and binding.user_id != f"test_{unique_id}"
        assert binding.metadata == {} and binding.email == ""
        assert len(attempts) == len(states) and completed == ["web", "mobile"]
    finally:
        get_settings().server.env = env
        providers["sber"] = original
        auth.reinitialize_providers()
        await runner.cleanup()
