# Сборки магазинов (iOS + Android, обе на Capacitor)

Каталог **`mobile/`** — оболочки, конфиги и документация для упаковки PWA в магазины приложений. **UI и бизнес-логика** — в `core/` и `apps/*/ui/`. iOS и Android используют один и тот же стек (Capacitor 8), общий [`capacitor.config.json`](capacitor.config.json) и общий веб-код; различия — только нативная подложка под каждую платформу.

**Следующий выпуск** — из корня `make mobile` для справки и `make mobile-check` для проверки окружения. **Сборка вариантов и релиз** → [mobile-engineer](../.cursor/skills/mobile-engineer/SKILL.md). Профили → [products.json](config/products.json).

## Операционные гиды

| Тема | Документ |
|------|----------|
| **iOS** — Capacitor, Xcode, safe area, иконки, OAuth | [`docs/IOS_CAPACITOR.md`](docs/IOS_CAPACITOR.md) |
| **Android** — Capacitor, AndroidManifest, App Links, FCM | [`android/README.md`](android/README.md) |
| **App Store** — где кликать в Apple | [`docs/APPLE_MANUAL.md`](docs/APPLE_MANUAL.md) |
| **App Store** — поля и тексты Linnex | [`docs/APP_STORE_LINNEX.md`](docs/APP_STORE_LINNEX.md) |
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

## Релизы и обновления

- Для отправки в стор проверьте встроенный UI, разрешения, идентификаторы и подпись. Стартует локальный документ из www. Вход и рабочие экраны открываются по HTTPS.
- Метаданные и скриншоты обновляются через API. Первичная настройка карточек и декларации — в консолях.
- **CI:** подпись только в защищённых ветках; секреты не в git. Lighthouse PWA по URL: [`.github/workflows/mobile-pwa-lighthouse.yml`](../.github/workflows/mobile-pwa-lighthouse.yml). Сборка Android AAB: [`.github/workflows/mobile-android-build.yml`](../.github/workflows/mobile-android-build.yml).

## Связь с репозиторием

| Компонент | Где |
|-----------|-----|
| Манифест, SW, offline | [`core/frontend/pwa/`](../core/frontend/pwa/) |
| Маршруты `/manifest.json`, `/sw.js`, `/.well-known/assetlinks.json`, `/.well-known/apple-app-site-association` | [`core/app/pwa_routes.py`](../core/app/pwa_routes.py) |
| Digital Asset Links (Android App Links) | `core/frontend/pwa/assetlinks.json`, шаблон [`assetlinks.json.example`](../core/frontend/pwa/assetlinks.json.example) |
| Universal Links (iOS) | `core/frontend/pwa/apple-app-site-association`; префиксы — [`platform-deeplink-paths.js`](../core/frontend/static/lib/utils/platform-deeplink-paths.js) |
| Мост Capacitor | [Сигналы приложения и вход](../core/frontend/static/lib/utils/mobile-shell.ts) |
| Регистрация push (web/iOS/Android) | [`core/frontend/static/lib/events/effects/pwa.effect.ts`](../core/frontend/static/lib/events/effects/pwa.effect.ts) |
| Доставка push (Web Push / APNs / FCM) | [`core/push/`](../core/push/) |

## Справочники

- [Дорожная карта магазинов (кратко)](docs/WATERFALL.md)
- [Tenant и start_url](docs/TENANT_START_URL.md)
- [РФ: учётки магазинов](docs/RU_OPS_ACCOUNTS.md)
- [QA-матрица перед релизом](docs/QA_MATRIX_TEMPLATE.md)

## Быстрый старт

```bash
cd mobile
npm install
./scripts/check-pwa-manifest-url.sh
```

Дальше — [`docs/WATERFALL.md`](docs/WATERFALL.md), [`android/README.md`](android/README.md), [`docs/IOS_CAPACITOR.md`](docs/IOS_CAPACITOR.md).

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
    WATERFALL.md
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
  config/                           # env.example, assetlinks.json.template
  www/                              # Локальный старт и выбор первого URL
```

## Секреты

В git **не коммитится**:
- iOS: `*.p8`, профили (`*.mobileprovision`), `Pods/`.
- Android: `*.jks`, `*.keystore`, `mobile/android/app/google-services.json`, локальные `local.properties`, `*.aab`/`*.apk`.
- Общее: `mobile/.env`.

Шаблоны: [`config/env.example`](config/env.example), [`config/assetlinks.json.template`](config/assetlinks.json.template).
