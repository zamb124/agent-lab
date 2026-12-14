# Android: Capacitor Shell для Google Play

Android-оболочка построена на **Capacitor 8** — тот же стек, что у iOS-сборки. ID обоих продуктов заданы в [products.json](../config/products.json); общий [`mobile/capacitor.config.json`](../capacitor.config.json), общий [`www/`](../www/), общий import map в `apps/<svc>/ui/index.html`. Веб-код, deeplink-префиксы и shell-helpers ([`native-app-shell.js`](../../core/frontend/static/lib/utils/native-app-shell.js) уже обрабатывает `androidBridge`) — без изменений между платформами.

## Предварительные условия

1. Проверьте доступность сайта из профиля LinnexShell.
2. Установлены **JDK 21** и **Android SDK** (`platforms;android-36`, `build-tools;35.0.0`).
3. В корне `mobile/`: `npm install`.

## Структура каталога

`mobile/android/` создан командой `npx cap add android` (см. ниже). Что в git, что нет — управляется [`mobile/.gitignore`](../.gitignore).

```
mobile/android/
  build.gradle, settings.gradle, gradle.properties     # Gradle root
  gradle/, gradlew, gradlew.bat                        # Gradle wrapper
  variables.gradle                                     # SDK/Android X версии
  capacitor.settings.gradle                            # генерируется cap sync, плагины (app/push)
  app/
    build.gradle                                       # applicationId, signingConfigs.release из ENV
    capacitor.build.gradle                             # генерируется cap sync
    src/main/
      AndroidManifest.xml                              # permissions + intent-filter с autoVerify (App Links)
      java/io/linnex/app/
        MainActivity.java
        LinnexBridgeWebChromeClient.java            # перехват window.open
      res/
        mipmap-*/ic_launcher*.png                      # генерируется scripts/generate/pwa_icons.py
        mipmap-anydpi-v26/ic_launcher*.xml             # adaptive icon
        values/ic_launcher_background.xml              # #1A1A2E
        ...
    google-services.json                               # секрет, см. ниже (FCM)
```

## Init / sync

Из корня `mobile/`:

```bash
npm run cap:android:init    # npx cap add android (или sync, если уже есть)
npm run cap:android:sync    # после правок capacitor.config.json / web-кода
npm run cap:android:open    # открыть проект в Android Studio
```

## Build (release AAB для Play)

Подпись — Play App Signing: локально только **upload key** (`*.jks`). Параметры берутся из ENV:

```bash
export ANDROID_KEYSTORE_PATH=/abs/path/linnex-upload.jks
export ANDROID_KEYSTORE_PASSWORD='...'
export ANDROID_KEY_ALIAS=linnex-upload
export ANDROID_KEY_PASSWORD='...'

npm run cap:android:build   # mobile/scripts/build-android.sh: cap sync android + ./gradlew bundleRelease
```

Результат: `mobile/android/app/build/outputs/bundle/release/app-release.aab`. Загружается в Play Console (см. [`docs/PLAY_MANUAL.md`](../docs/PLAY_MANUAL.md), п. 7).

Без ENV сборка пройдёт, но AAB **не будет подписан** — Play Console такой не примет; в логах Gradle будет `WARN: подпись не настроена`.

## Window.open

Внутренние ссылки открывает веб-интерфейс. [MainActivity](app/src/main/java/io/linnex/app/MainActivity.java) подключает обработчик новых окон, системную навигацию и локальную панель запуска.

## App Links (Digital Asset Links)

`intent-filter` с `android:autoVerify="true"` для апексов и wildcard-поддоменов (синхронизировано с [`mobile/ios/App/App/App.entitlements`](../ios/App/App/App.entitlements)):

- `linnex.io` + `*.linnex.io`
- `humanetic.ru` + `*.humanetic.ru`
- `agents-lab.ru` + `*.agents-lab.ru`

Wildcard покрывает tenant slug-поддомены каждой компании (`artflash.linnex.io`, `mycompany.linnex.io`, …) — пользователь нажимает `https://artflash.linnex.io/sync/c/...` в любом приложении и попадает прямо в Linnex. Префиксы путей синхронизированы с [`DEEPLINK_PATH_PREFIXES`](../../core/frontend/static/lib/utils/platform-deeplink-paths.js).

**Верификация:** wildcard-хосты требуют Android 12+ (API 31+). Android берёт `assetlinks.json` с **апексного** домена (`https://linnex.io/.well-known/assetlinks.json`) — этот один файл покрывает и сам апекс, и все его поддомены. То есть монтировать отдельный JSON на каждый slug **не нужно**, достаточно по одному файлу на корневой домен (`linnex.io`, `humanetic.ru`, `agents-lab.ru`).

Шаблон содержимого — [`../config/assetlinks.json.template`](../config/assetlinks.json.template). В `sha256_cert_fingerprints` нужны **оба** fingerprint: upload key и Play App Signing key — оба берутся в **Play Console → Release → Setup → App signing** после первой загрузки AAB.

`Content-Type: application/json` обязателен. Бэкенд платформы регистрирует маршрут условно (если `core/frontend/pwa/assetlinks.json` существует, см. [`core/app/pwa_routes.py`](../../core/app/pwa_routes.py)).

## Push (FCM)

См. [`docs/PUSH_PARITY.md`](../docs/PUSH_PARITY.md). Кратко:

1. Firebase Console → Add app → Android, package `io.linnex.app`. Скачать `google-services.json` → положить в `mobile/android/app/google-services.json` (в `.gitignore`).
2. `mobile/android/build.gradle` уже содержит `classpath 'com.google.gms:google-services:...'`; `mobile/android/app/build.gradle` подключает плагин при наличии файла.
3. Service account JSON (Firebase Console → Project settings → Service accounts → Generate new private key) → ENV `PUSH__FCM_CREDENTIALS_JSON` или поле `push.fcm_credentials_json` в `conf.json`. См. [`core/push/fcm_credentials.py`](../../core/push/fcm_credentials.py), [`core/push/fcm_service.py`](../../core/push/fcm_service.py).

## Вход и запуск

OAuth открывается в Auth Tab. Возврат выполняется по схеме applicationId. Для системного экрана используются AndroidX SplashScreen, тёмный фон и значок профиля. [Панель запуска](app/src/main/java/io/linnex/app/LaunchPanel.java) работает независимо от загрузки сайта.

## Обновление только веба

После публикации в Play обновления UI/логики на сайте подхватываются без пересборки AAB, пока не меняются `applicationId`, signing, разрешения, версии нативных плагинов или хосты для App Links.

## Альтернативные витрины

Для [RuStore](../../.cursor/skills/mobile-engineer/rustore.md) получи универсальный APK с подписью Google Play. У AAB ключ загрузки и ключ подписи установленного приложения могут различаться. Проверь сертификат, App Links и запуск вне Play.
