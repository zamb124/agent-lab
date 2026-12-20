"""Real esbuild outputs and production HTTP middleware, including conditional requests."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from core.app.pwa_routes import register_platform_pwa_routes
from core.middleware.deployment_headers import DeploymentHeadersMiddleware

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


def test_shared_manifest_cache_preserves_worker_policy() -> None:
    app = FastAPI()
    app.add_middleware(DeploymentHeadersMiddleware)
    register_platform_pwa_routes(app, Path.cwd())
    with TestClient(app) as client:
        response = client.get("/manifest.json")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, max-age=60, must-revalidate"
        assert response.content == Path("core/frontend/pwa/manifest.json").read_bytes()
        worker = client.get("/sw.js")
        assert worker.status_code == 200 and "no-store" in worker.headers["cache-control"]
        assert client.get("/offline.html").headers["cache-control"] == "no-cache, must-revalidate"


@pytest.mark.parametrize(("prefix", "directory", "chunks", "entry"), [
    ("/static/frontend", "apps/frontend/ui-dist", "chunks", "index.js"),
    ("/flows/static", "apps/flows/ui-dist", "chunks", "index.js"),
    ("/static/core/lib", "core/frontend/embed-dist", "_chunks", "pwa/sw.js"),
])
def test_compiled_module_revalidation(prefix: str, directory: str, chunks: str, entry: str) -> None:
    root = Path(directory)
    module = next((root / chunks).glob("*.js"))
    path = f"{prefix}/{chunks}/{module.name}"
    app = FastAPI()
    app.add_middleware(DeploymentHeadersMiddleware)
    app.mount(prefix, StaticFiles(directory=root))
    with TestClient(app) as client:
        asset = client.get(path)
        assert asset.status_code == 200 and asset.content == module.read_bytes()
        immutable = "private, max-age=31536000, immutable"
        assert asset.headers["cache-control"] == immutable
        assert client.head(path).headers["cache-control"] == immutable
        cached = client.get(path, headers={"If-None-Match": asset.headers["etag"]})
        assert cached.status_code == 304 and cached.content == b""
        assert cached.headers["cache-control"] == immutable
        stable = client.get(f"{prefix}/{entry}")
        assert stable.status_code == 200
        assert stable.headers["cache-control"] == "no-cache, must-revalidate"
        for suffix in ("missing-ABCDEFGH.js", module.name + ".map"):
            other = client.get(f"{prefix}/{chunks}/{suffix}")
            assert other.status_code == (404 if suffix.startswith("missing") else 200)
            assert "immutable" not in other.headers["cache-control"]


def test_only_core_webfonts_have_short_cache() -> None:
    root = Path("core/frontend/static")
    app = FastAPI()
    app.add_middleware(DeploymentHeadersMiddleware)
    app.mount("/static/core", StaticFiles(directory=root))
    app.mount("/other", StaticFiles(directory=root))
    font = "/assets/fonts/inter/InterVariable.woff2"
    with TestClient(app) as client:
        path = "/static/core" + font
        response = client.get(path)
        assert response.status_code == 200 and response.content == (root / font[1:]).read_bytes()
        policy = "private, max-age=60, must-revalidate"
        assert response.headers["cache-control"] == policy
        cached = client.get(path, headers={"If-None-Match": response.headers["etag"]})
        assert cached.status_code == 304 and not cached.content and cached.headers["cache-control"] == policy
        for url, status in (("/other" + font, 200), (path + ".woff2", 404), ("/static/core/assets/fonts/platform-fonts.css", 200)):
            other = client.get(url)
            assert other.status_code == status and other.headers["cache-control"] == "no-cache, must-revalidate"
