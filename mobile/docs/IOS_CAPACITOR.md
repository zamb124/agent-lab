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
- [ ] Описание в App Store явно перечисляет: чаты, звонки, CRM, агенты — то, что отличает клиент от «оболочки вокруг сайта».

**Технические напоминания**

- `Info.plist`: `NSCameraUsageDescription`, `NSMicrophoneUsageDescription` для WebRTC и голосовых.
- Прогон на физическом iPhone: Sync (звонок, сообщение, голосовое, файл).

## Universal Links (ссылка из Mail / Notes открывает приложение)

1. На сервере: **`GET https://<домен>/.well-known/apple-app-site-association`** — JSON без расширения (в репозитории: **`core/frontend/pwa/apple-app-site-association`**, отдаёт **`pwa_routes.py`**). Префиксы **`paths`** в файле должны совпадать с **`DEEPLINK_PATH_PREFIXES`** в **`core/frontend/static/lib/utils/platform-deeplink-paths.js`**.
2. В приложении: **`App.entitlements`** — **`com.apple.developer.associated-domains`**, значения **`applinks:linnex.io`**, **`applinks:www.linnex.io`** и **`applinks:*.linnex.io`** (wildcard для tenant-поддоменов вида **`artflash.linnex.io`**); аналогично для **`humanetic.ru`** и **`agents-lab.ru`**. Файл в репо: **`mobile/ios/App/App/App.entitlements`**. Apple для wildcard-записей подтягивает **AASA** с каждого поддомена при первом открытии — наш бэкенд отдаёт **`/.well-known/apple-app-site-association`** через **`core/app/pwa_routes.py`** на любом хосте, который ходит в тот же образ, поэтому отдельный файл для каждого slug не нужен.
3. Плагин **`@capacitor/app`**: **`npm install`** в **`mobile/`**, **`npx cap sync ios`**. В веб-странице: **`platform-deeplink-init.js`** (подключение из **`app-loader.js`**) подписывается на **`appUrlOpen`** и делает **`location.assign`** на внутренний маршрут; фильтр URL — **`isInternalProductNavigationUrl`** в **`native-app-shell.js`**.
4. Проверка: [Apple App Search API Validation](https://search.developer.apple.com/appsearch-validation-tool/) или открытие ссылки из Notes на устройстве с установленной сборкой.

Ручной чеклист: сохранить ссылку **`https://linnex.io/join`** (или другой согласованный path) в Notes → по нажатию открывается приложение → в WebView загружается ожидаемый path.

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
