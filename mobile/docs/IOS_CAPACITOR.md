# iOS: Capacitor (WKWebView + удалённый URL)

Публикация в App Store требует нативного бинарника. Оболочка загружает тот же production URL, что и браузер; бизнес-логика остаётся в репозитории платформы (`core/`, `apps/`).

## Предварительные условия

1. Production URL и PWA (`manifest`, `sw.js`, HTTPS) доступны так же, как для браузера (см. [`mobile/README.md`](../README.md)).
2. macOS: установлен **полный Xcode** из App Store (не только Command Line Tools). В терминале: `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`, затем `xcodebuild -version`.
3. **CocoaPods**: `brew install cocoapods` (или `gem install cocoapods`). После `cap add ios` / `cap sync ios` при ошибке pod выполните: `cd ios/App && pod install`.
4. В **`mobile/`**: `npm install`.

## Инициализация (первый раз)

Capacitor требует `webDir`: в репозитории уже есть минимальный [`../www/index.html`](../www/index.html) (заглушка под remote URL).

Единый [конфиг](../capacitor.config.json) применяется через [подготовку профиля](../scripts/prepare.ts).

```bash
cd mobile
npx cap add ios
npx cap sync ios
npx cap open ios
```

## Обязательные доработки в Xcode

- **Signing & Capabilities:** команда разработчика, bundle id.
- **Info.plist:** `NSCameraUsageDescription`, `NSMicrophoneUsageDescription` (и при необходимости для файлов/фото) — тексты на языке пользователя.

## App Store: Guideline 4.2 (не «просто сайт»)

При ревью покажите переход из уведомления в задачу и возврат к диалогу после системного входа.

**Минимальный набор для продуктовой заявки**

- [ ] Нативный **splash** / launch screen (бренд Linnex).
- [ ] Работа **offline** на уровне ожиданий: показ [`/offline.html`](../../core/app/pwa_routes.py) или эквивалент при отсутствии сети.
- [ ] Экран **«О приложении»** или раздел настроек с версией, ссылками на Privacy Policy и поддержку.
- [ ] Описание в App Store явно перечисляет: чаты, звонки, NetWorkle, агенты — то, что отличает клиент от «оболочки вокруг сайта».

**Технические напоминания**

- `Info.plist`: `NSCameraUsageDescription`, `NSMicrophoneUsageDescription` для WebRTC и голосовых.
- Прогон на физическом iPhone: Sync (звонок, сообщение, голосовое, файл).

## Universal Links (ссылка из Mail / Notes открывает приложение)

1. `npm run build:ui` создаёт `apple-app-site-association` из [профилей продуктов](../config/products.json). Адрес на сервере — `/.well-known/apple-app-site-association`. Каждый маршрут принадлежит одному продукту.
2. `prepare.ts` формирует Associated Domains из тех же хостов, что и Android. Для входа системная сессия использует Bundle ID вызывающего приложения. Завершение входа идёт запросом внутри WebView.
3. Установите оба приложения. Откройте из Notes `https://linnex.io/flows/` и `https://linnex.io/join`. Первую ссылку должен принять Agents, вторую — Linnex. Проверьте холодный и повторный старт, вход и отмену. Отдельно сверяйте [кэш Apple](https://app-site-association.cdn-apple.com/a/v1/linnex.io).

## Пуши

Веб Push в установленной из App Store WKWebView-оболочке **не** эквивалентен Safari PWA; для фоновых уведомлений используются **APNs** и плагин **`@capacitor/push-notifications`** (см. [`PUSH_PARITY.md`](PUSH_PARITY.md)).

**Xcode:** Target приложения → **Signing & Capabilities** → **+ Capability** → **Push Notifications** (профиль подписи должен быть с включённым Push для этого App ID). После добавления плагина: `npm install` в **`mobile/`**, **`npx cap sync ios`**.

В репозитории уже задано: **`AppDelegate.swift`** — пересылка APNs-токена в плагин (`NotificationCenter` + `.capacitorDidRegisterForRemoteNotifications` / `didFail…`, как в [документации плагина](https://capacitorjs.com/docs/apis/push-notifications)); **`App.entitlements`** — **`aps-environment` = `development`** для отладки по проводу; для **TestFlight / App Store** в Release обычно нужно **`production`** (Xcode при capability часто выставляет сам по конфигурации). **`Info.plist`** — **`UIBackgroundModes` → `remote-notification`**.

Ключ Apple (`.p8`), Team ID, Key ID и **Bundle ID** задаются на сервере в **`push.apns_*`** / ENV **`PUSH__APNS_*`**.

## Запуск, вход и переходы

[ShellController](../ios/App/App/ShellController.swift) управляет нативной панелью загрузки, ошибкой и повтором, а также системной сессией ASWebAuthenticationSession. Схема возврата совпадает с Bundle ID. Для внутренних ссылок используется текущий WebView. Список доменов платформы задаёт [общий конфиг](../capacitor.config.json). При открытой модалке свайп истории выключен.

## Safe area и shell (тот же веб, что в браузере)

Вёрстка общая с PWA и вебом: **`viewport-fit=cover`**, токены **`--platform-safe-*`** в **`core/frontend/static/assets/css/tokens.css`**, хедер страниц **`page-header`** со sticky и отступом под вырез, контейнер **`platform-island`** с нижним inset на мобилке, полноэкранный **`glass-modal`** без полей у overlay на fullscreen. В **`capacitor.config.json`** для iOS задано **`contentInset: "never"`** (safe area только из CSS, без дублирования от WKWebView). Подробнее — **`.cursor/rules/ui_components.mdc`** § Mobile shell.

## Иконка приложения (Linnex)

Единый знак с главной: **`core/frontend/static/assets/service_logos/frontend_logo.svg`** на фоне **`#1a1a2e`** (как **`background_color`** в PWA manifest). PNG для PWA: **`core/frontend/static/pwa/icons/`**; иконка App Store / Xcode: **`mobile/ios/App/App/Assets.xcassets/AppIcon.appiconset/AppIcon-512@2x.png`** (1024×1024).

Пересборка всех размеров после смены логотипа или фона:

```bash
cd /path/to/agent-lab
uv sync
uv run python -m scripts.generate.pwa_icons
```

Зависимость генератора: **`skia-python`** (группа **`dev`** в `pyproject.toml`). После обновления **`AppIcon`** — снова **`npx cap sync ios`** при необходимости.

## Синхронизация после смены конфига

```bash
cd mobile
npx cap sync ios
```

## CocoaPods: `Pods-App.release.xcconfig` не найден

Каталог **`mobile/ios/App/Pods`** не коммитится; файлы появляются после **`pod install`**. Локально:

```bash
cd mobile && npm install
cd ios/App && pod install
```

Открывать **`App.xcworkspace`**, не `App.xcodeproj`.

**Xcode Cloud** (путь вида `/Volumes/workspace/repository/...`): в корне репозитория добавлен **`ci_scripts/ci_post_clone.sh`** — после клона выполняет `npm ci` в `mobile/` и **`pod install`** в `mobile/ios/App`. В настройках workflow должен быть выбран тот же репозиторий; при ошибке `npm ci` проверьте актуальность `package-lock.json`.

## Сборка: Sandbox deny на `Pods-App-frameworks.sh`

Если Xcode пишет `Sandbox: bash deny file-read-data` на скрипт из Pods — в проекте отключён песочный режим для user scripts: **Build Settings** → **User Script Sandboxing** → **No** (в репозитории для target App выставлено `ENABLE_USER_SCRIPT_SANDBOXING = NO` в `App.xcodeproj`).
