# Скриншот-тесты Linnex Desktop (companion UI)

Движок прогоняет десктопный компаньон (Tauri webview) в Playwright против
реального тестового стека и одновременно генерирует идеальные пользовательские
инструкции со скриншотами высокого разрешения — по канону documentator
(`@pytest.mark.scenario`, `ScenarioRecorder`, `docs/scenarios`).

## Почему не нужен tauri-driver

Чат и весь UI компаньона — те же самые Lit-компоненты платформы
(`<platform-flow-ui>`, без дублирования). Tauri webview — системный браузер
(Edge WebView2 / WKWebView / WebKitGTK), поэтому Playwright видит ровно тот же
DOM. Нативный слой разделён на две части:

- **Rust IPC** (`workspace_jail`, `local_tools`, `os_sandbox`, `auth_store`,
  `file_transfer`) — покрыт 82 cargo-тестами на macOS, Windows и Linux
  (`.github/workflows/desktop-ci.yml`), включая реальный seatbelt и Job Objects;
- **UI/contract интеграция** — эти scenario-тесты: мок `window.__TAURI__`
  (`harness.MOCK_TAURI_BRIDGE_JS`) исполняет те же invoke-команды в реальной
  temp-папке, так что approval-карточки, выбор workspace и логин ходят
  по-настоящему через companion shell.

## Запуск

```bash
make test-up
uv run pytest tests/ui/desktop/ -q
```

Скриншоты и инструкции складываются в `docs/scenarios/desktop-<slug>/` рядом с
README — стабильные смысловые имена файлов, высокое разрешение 1440×900.
