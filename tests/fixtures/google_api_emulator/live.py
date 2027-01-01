"""The same emulator used by unit tests, shared across the HTTP and TaskIQ processes."""

from tests.fixtures.google_api_emulator.app import create_google_api_emulator_app
from tests.fixtures.google_api_emulator.handle import authorized_store

app = create_google_api_emulator_app(authorized_store())


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
