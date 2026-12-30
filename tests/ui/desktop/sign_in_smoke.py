"""Первый вход в нативном окне с настоящим UI и локальными ответами OAuth и API."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import override
from urllib.parse import parse_qs, urlsplit

from core.types import parse_json_object
from tests.ui.desktop.native import REPO_ROOT, start_native_app

_FRONTEND = REPO_ROOT / "apps/frontend/ui-dist"
_DRIVER = """
<script>
window.addEventListener('error', e => fetch('/failure?reason=' + encodeURIComponent(e.message)));
const step = setInterval(() => {
    if (navigator.userAgent.includes('Windows') && !window.chrome?.webview) {
        clearInterval(step);
        fetch('/failure?reason=outside-WebView2');
        return;
    }
    const provider = document.querySelector('auth-modal')?.shadowRoot
        ?.querySelector('platform-icon[name="yandex"]')?.closest('button');
    if (provider && !provider.disabled) {
        clearInterval(step);
        provider.click();
        return;
    }
    const modal = document.querySelector('company-modal')?.shadowRoot;
    const name = modal?.querySelector('platform-field[type=string]');
    if (name && !name.dataset.filled) {
        name.dataset.filled = 'yes';
        name.dispatchEvent(new CustomEvent('change', { detail: { value: 'Lab' } }));
    }
    const party = modal?.querySelector('.choices button');
    if (party && party.getAttribute('aria-pressed') !== 'true') party.click();
    const age = modal?.querySelector('.agreement platform-field');
    if (age && !age.dataset.filled) {
        age.dataset.filled = 'yes';
        age.dispatchEvent(new CustomEvent('change', { detail: { value: true } }));
    }
    const create = modal?.querySelector('platform-button[data-form-submit]')
        ?.shadowRoot?.querySelector('button:enabled');
    const stage = age ? 'accept' : 'details';
    if (create && create.dataset.sent !== stage) {
        create.dataset.sent = stage;
        create.click();
        return;
    }
    const page = document.querySelector('frontend-app')?.shadowRoot?.querySelector('desktop-auth-page');
    const approve = page?.shadowRoot?.querySelector('.card:not([hidden]) platform-button')
        ?.shadowRoot?.querySelector('button:enabled');
    if (approve && location.search.includes('signed=1') && !modal) {
        clearInterval(step);
        approve.click();
    }
}, 150);
</script>
"""


async def check_sign_in(folder: Path, binary: Path) -> None:
    steps: list[str] = []
    link = ""
    challenge = ""

    class Gateway(BaseHTTPRequestHandler):
        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

        def reply(self, body: object, status: int = 200, content: str = "application/json") -> None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(data)))
            if self.path == "/frontend/api/companies":
                self.send_header("Set-Cookie", "session=company; Path=/; HttpOnly")
            self.end_headers()
            _ = self.wfile.write(data)

        def do_GET(self) -> None:
            nonlocal link, challenge
            url = urlsplit(self.path)
            path = url.path
            q = parse_qs(url.query)
            if path.startswith("/static/"):
                for prefix, root in [
                    ("/static/frontend/", _FRONTEND),
                    ("/static/core/lib/", REPO_ROOT / "core/frontend/embed-dist"),
                ]:
                    if path.startswith(prefix):
                        asset = (root / path.removeprefix(prefix)).resolve()
                        if asset.is_relative_to(root) and asset.is_file() and asset.suffix == ".js":
                            return self.reply(asset.read_bytes(), content="text/javascript")
                return self.reply({}, 404)
            steps.append(path)
            if path == "/desktop-auth":
                assert q["client"] == ["desktop"]
                if not link:
                    link = self.path
                    challenge = q["challenge"][0]
                page = (_FRONTEND / "index.html").read_text(encoding="utf-8")
                return self.reply((page + _DRIVER).encode(), content="text/html; charset=utf-8")
            if path == "/frontend/api/platform/brand":
                return self.reply(
                    dict(
                        base_domain="127.0.0.1",
                        platform_name="Linnex",
                        support_email="a@example.org",
                        apex_origin=origin,
                        logo_path="/logo.png",
                        models_product_name="Models",
                        voice_product_name="Voice",
                        llms_display_label="Models",
                        flows_product_label="Flows",
                        supported_domains=["127.0.0.1"],
                    )
                )
            if "/api/i18n/" in path:
                return self.reply(
                    {
                        p.stem: json.loads(p.read_text(encoding="utf-8"))
                        for p in (REPO_ROOT / "core/i18n/translations/en").glob("*.json")
                    }
                )
            if path.endswith("/auth/me"):
                if "session=new" not in self.headers.get("Cookie", ""):
                    return self.reply({}, 401)
                return self.reply(
                    dict(user_id="new", name="Test", company_id=None, can_admin=False)
                )
            if path.endswith("/auth/providers"):
                return self.reply({"providers": [{"name": "yandex"}, {"name": "google"}]})
            if path.endswith("/auth/demo/status"):
                return self.reply({"enabled": False})
            if path.endswith("/auth/login/yandex"):
                assert q["return_path"] == [link]
                return self.reply({"auth_url": origin + "/auth/callback/yandex"})
            if path == "/auth/callback/yandex":
                self.send_response(303)
                self.send_header("Set-Cookie", "session=new; Path=/; HttpOnly")
                self.send_header("Location", link + "&signed=1")
                self.end_headers()
                return
            if path.endswith("/companies/me"):
                return self.reply({"items": []})
            if path == "/failure":
                steps.append(q["reason"][0])
            self.reply({})

        def do_POST(self) -> None:
            steps.append(self.path)
            body = parse_json_object(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or "{}")
            if self.path.endswith("/companies/check-slug"):
                return self.reply({"available": True, "slug": "lab"})
            if self.path == "/frontend/api/companies/offer":
                assert body["draft"] == {"name": "Lab", "slug": "lab"}
                assert body["party"] == {"kind": "personal", "authority": "self", "inn": ""}
                return self.reply(dict(
                    offer_id="a" * 32, digest="c" * 64, expires_at="2099-01-01T00:00:00Z",
                    text="Exact offer", action="Accept and create", adult_label="I am 18 or older",
                    authority_label="",
                ))
            if self.path == "/frontend/api/companies":
                assert body["draft"] == {"name": "Lab", "slug": "lab"}
                assert body["confirmation"] == {
                    "offer_id": "a" * 32, "digest": "c" * 64, "adult": True, "authorized": False, "accepted": True,
                }
                return self.reply(dict(company_id="company", name="Lab", redirect_url="/dashboard"))
            if self.path == "/frontend/api/desktop-auth/approve":
                assert "session=company" in self.headers.get("Cookie", "")
                assert steps.count("/frontend/api/companies") == 1
                assert body["code_challenge"] == challenge
                callback = f"http://127.0.0.1:{body['callback_port']}/auth/callback?code=mock&state={body['handoff_state']}"
                return self.reply({"redirect_url": callback})
            if self.path == "/frontend/api/desktop-auth/exchange":
                assert body["handoff_code"] == "mock"
                verifier = body["code_verifier"]
                assert isinstance(verifier, str)
                digest = hashlib.sha256(verifier.encode()).digest()
                assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == challenge
                return self.reply(
                    dict(
                        company_id="company",
                        company_name="Lab",
                        company_subdomain="lab",
                        user_id="new",
                        user_name="Test",
                        api_key="test",
                    )
                )
            self.reply({})

    with ThreadingHTTPServer(("127.0.0.1", 0), Gateway) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        app = await start_native_app(origin, folder, binary=binary)
        try:
            async with asyncio.timeout(45):
                cta = "document.querySelector('companion-shell')?.shadowRoot?.querySelector('.center button.cta:enabled')"
                while not await app.driver.execute(f"return !!{cta}"):
                    await asyncio.sleep(0.2)
                _ = await app.driver.execute(f"{cta}.click(); return true;")
                while not (app.config_dir / "credentials.json").exists():
                    assert "/failure" not in steps, steps
                    await asyncio.sleep(0.2)
                assert steps.count("/auth/callback/yandex") == 1
                assert steps.count("/frontend/api/desktop-auth/exchange") == 1
        finally:
            print("Native sign-in", sys.platform, steps[:45])
            await app.close()
            server.shutdown()
