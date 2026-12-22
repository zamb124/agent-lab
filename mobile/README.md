# Мобильные приложения Linnex

Общий веб-интерфейс и бизнес-логика живут в `core/` и `apps/*/ui/`. iOS и Android используют Capacitor 8, Аврора — Qt и Chromium WebView. Все три платформы берут параметры запуска из [LinnexShell](capacitor.config.json) и [каталога продуктов](config/products.json). Статус порта Авроры и порядок проверки указаны в [плане выпуска](docs/AURORA.md).

**Следующий выпуск** — из корня `make mobile` для справки и `make mobile-check` для проверки окружения iOS и Android. **Сборка вариантов и релиз** → [mobile-engineer](../.cursor/skills/mobile-engineer/SKILL.md). Профили → [products.json](config/products.json).

## Операционные гиды

| Тема | Документ |
|------|----------|
| **Аврора** — окружение, эмулятор, подпись RPM и RuStore | [План выпуска и приёмка](docs/AURORA.md) |
| **ASO** — названия, тексты, запросы и снимки для всех магазинов | [Каталог RU/EN](config/aso.json) · [автоматически при сборке](docs/ASO.md) |
| **iOS** — Capacitor, Xcode, safe area, иконки, OAuth | [`docs/IOS_CAPACITOR.md`](docs/IOS_CAPACITOR.md) |
| **Android** — Capacitor, AndroidManifest, App Links, FCM | [`android/README.md`](android/README.md) |
| **App Store** — где кликать в Apple | [`docs/APPLE_MANUAL.md`](docs/APPLE_MANUAL.md) |
| **App Store** — поля и тексты Linnex | [`docs/APP_STORE_LINNEX.md`](docs/APP_STORE_LINNEX.md) |
| **RuStore** — отдельный APK с подписью Play для устройств без Google Play, проверка и обновление черновика | [Инструкция выпуска](../.cursor/skills/mobile-engineer/rustore.md) · [Доступ к API](docs/ASO.md#доступ-к-rustore) |
| **Google Play** — где кликать в Console | [`docs/PLAY_MANUAL.md`](docs/PLAY_MANUAL.md) |
| **Google Play** — поля и тексты Linnex | [`docs/PLAY_LINNEX.md`](docs/PLAY_LINNEX.md) |
| **Push** — паритет Web / APNs / FCM | [`docs/PUSH_PARITY.md`](docs/PUSH_PARITY.md) |
| **Скриншоты** — ресайз под слоты ASC и Play | [`screens/README.md`](screens/README.md), `uv run python mobile/screens/generate_app_store_screenshots.py` |

## Уведомления

[Маршруты, подключение приложения и проверка push](docs/PUSH_PARITY.md) · `make mobile-push-check`.

## Проверки PWA (production)

Нужны для той же среды, что откроет оболочка.

- Манифест и SW: [`scripts/check-pwa-manifest-url.sh`](scripts/check-pwa-manifest-url.sh) — в `mobile/.env` задать `PWA_MANIFEST_URL` (см. [`config/env.example`](config/env.example)).
- Lighthouse: `export PWA_LIGHTHOUSE_URL="https://<host>/"`, затем [`scripts/run-lighthouse-ci.sh`](scripts/run-lighthouse-ci.sh) или `npm run pwa:lighthouse` в `mobile/`; пороги — [`lighthouserc.json`](lighthouserc.json).
- VAPID: `GET /<service>/api/push/vapid-public-key` на том же origin (см. [`core/push/router.py`](../core/push/router.py)).

## Старт приложения

Обе ОС открывают локальный [index.html](www/index.html). [Подготовка](scripts/prepare.ts) подставляет профиль, адрес входа и хосты продукта. Холодная ссылка обрабатывается в локальном документе, тёплая — в активном интерфейсе. Параметры панели ожидания берутся из [общего конфига](capacitor.config.json). Системная авторизация завершается в исходном приложении по одноразовому подтверждению. При обновлении сначала опубликуйте сервер и UI, затем пакеты.

## Быстрый запуск

Код интерфейса приходит с сайта. Для обновления страниц, стилей и сценариев входа достаточно серверного релиза. В пакет приложения входит стартовая страница с выбором адреса. Она не хранит копию интерфейса и не задаёт его версию.

При запуске с иконки [модуль входа](../apps/frontend/ui/launch.ts) проверяет сессию на сервере. Linnex Agents переходит в раздел агентов. Linnex на домене компании параллельно читает профиль и сохранённый диалог. Диалог откроется только при совпадении пользователя и компании. Для входа, смены компании из уведомления или открытия рабочего стола модуль передаёт уже полученный ответ обычному приложению. Явная ссылка имеет приоритет.

При первом открытии сервис загружается по сети. После запуска приложение сохраняет его модули, стили, шрифты и иконки. Сначала скачиваются файлы для старта, затем остальные модули и небольшие изображения. При включённой экономии трафика или соединении 2G, если WebView сообщает об этом, остаётся только первый этап. Видео и крупные иллюстрации загружаются по запросу.

[Сборка UI](../scripts/build/ui-release.ts) формирует один манифест на сервис. [Service Worker](../core/frontend/static/lib/pwa/ui-cache.ts) сверяет SHA-256 каждого файла и открывает доступ к версии после загрузки всего стартового набора. Сервисы в одном приложении на одном домене переиспользуют файлы с одинаковыми адресами и содержимым. Хранятся две последние версии каждого сервиса.

Когда открытое приложение замечает смену версии в `/health`, оно запрашивает свежий манифест. Новая версия начинает работать при следующей загрузке страницы. Прерванную загрузку приложение повторит при открытии. Очистка хранилища или отсутствие поддержки Service Worker возвращает обычную сетевую загрузку. Для входа, HTML и свежих данных нужен интернет.

В iOS для этого нужна сборка с `WKAppBoundDomains`. Изменения нативных функций, прав и доменов выпускаются через магазины. Серверная сборка не меняет код оболочки.

## Релизы и обновления

- Для отправки в стор проверьте встроенный UI, разрешения, идентификаторы и подпись. Стартует локальный документ из www. Вход и рабочие экраны открываются по HTTPS.
- Метаданные и скриншоты обновляются через API. Первичная настройка карточек и декларации — в консолях.
- **CI:** подпись только в защищённых ветках; секреты не в git. Lighthouse PWA по URL: [`.github/workflows/mobile-pwa-lighthouse.yml`](../.github/workflows/mobile-pwa-lighthouse.yml). Сборка Android AAB: [`.github/workflows/mobile-android-build.yml`](../.github/workflows/mobile-android-build.yml).

## Связь с репозиторием

| Компонент | Где |
|-----------|-----|
| Манифест, SW, offline | [`core/frontend/pwa/`](../core/frontend/pwa/) |
| Маршруты `/manifest.json`, `/sw.js`, `/.well-known/assetlinks.json`, `/.well-known/apple-app-site-association` | [`core/app/pwa_routes.py`](../core/app/pwa_routes.py) |
| App Links и Universal Links | [Профили](config/products.json) и [генератор](../scripts/build/mobile-links.ts). `npm run build:ui` создаёт оба файла в `core/frontend/embed-dist/pwa`. |
| Мост Capacitor | [Сигналы приложения и вход](../core/frontend/static/lib/utils/mobile-shell.ts) |
| Регистрация push (web/iOS/Android) | [`core/frontend/static/lib/events/effects/pwa.effect.ts`](../core/frontend/static/lib/events/effects/pwa.effect.ts) |
| Доставка push (Web Push / APNs / FCM) | [`core/push/`](../core/push/) |

## Справочники

- [Tenant и start_url](docs/TENANT_START_URL.md)
- [РФ: учётки магазинов](docs/RU_OPS_ACCOUNTS.md)
- [QA-матрица перед релизом](docs/QA_MATRIX_TEMPLATE.md)

## Быстрый старт

```bash
cd mobile
npm install
./scripts/check-pwa-manifest-url.sh
```

Дальше — [`android/README.md`](android/README.md), [`docs/IOS_CAPACITOR.md`](docs/IOS_CAPACITOR.md).

## Структура каталога

```
mobile/
  capacitor.config.json
  package.json
  lighthouserc.json
  android/                          # Capacitor Android (см. android/README.md)
    app/                            # Gradle module: src/main/{AndroidManifest, java, res}
    build.gradle, settings.gradle, ...
  ios/App/                          # Capacitor iOS (см. docs/IOS_CAPACITOR.md)
  docs/
    IOS_CAPACITOR.md
    APPLE_MANUAL.md
    APP_STORE_LINNEX.md
    PLAY_MANUAL.md
    PLAY_LINNEX.md
    PUSH_PARITY.md
    TENANT_START_URL.md
    RU_OPS_ACCOUNTS.md
    QA_MATRIX_TEMPLATE.md
  scripts/
    init-android.sh, build-android.sh
    check-pwa-manifest-url.sh, run-lighthouse-ci.sh
  screens/                          # Скриншоты + Play feature graphic + Play 512 icon
  config/                           # env.example, products.json
  www/                              # Локальный старт и выбор первого URL
```

## Секреты

В git **не коммитится**:
- iOS: `*.p8`, профили (`*.mobileprovision`), `Pods/`.
- Android: `*.jks`, `*.keystore`, `mobile/android/app/google-services.json`, локальные `local.properties`, `*.aab`/`*.apk`.
- Общее: `mobile/.env`.

[Пример настроек окружения](config/env.example).
