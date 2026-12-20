# Повторный выпуск и восстановление

## После перерыва или смены Mac

- Открой корень Git с актуальными `mobile/`, `mk/mobile.mk` и `.cursor/skills/mobile-engineer/`. Установи Node 24 или 26, npm и инструменты нужной ОС ниже. `make mobile-test` проверяет четыре профиля без ключей. Зависимости проекта устанавливаются автоматически по lock-файлам.
- Запусти `make mobile-check` или укажи `PLATFORM=ios` / `PLATFORM=android`. Команда проверяет локальное окружение и читает Play internal. Права на отправку подтверждает только принятая загрузка.
- Сверь [требования Apple к SDK](https://developer.apple.com/support/upcoming-requirements/) и [Google к target API](https://developer.android.com/google/play/requirements/target-sdk). Открой консоли Apple, Google Play и RuStore по [ссылкам профилей](SKILL.md), проверь соглашения, подписку Apple, права и загруженные номера. Учитывай истёкшие и обрабатываемые сборки Apple, в Play — весь App Bundle Explorer, включая другие треки.
- Выполни [команды выпуска](SKILL.md#повторный-выпуск). Перед отправкой проверь установку, вход, выбор компании, основной сценарий и возврат в нужный экран. Обе команды печатают пути к бинарнику и витрине выбранной ОС. Перенеси папку с `index.html` до очистки временных файлов. В CI скачай артефакт с суффиксом `-aso`.

## Параметры CI

После [первичной настройки](setup.md) агент запускает команды из доверенной ветки. Входы — `PRODUCT` (linnex или agents), `VERSION` (x.y.z), `BUILD` (положительное целое выше использованных в этом сторе для ID). Экспортируй их в окружение из релиза CI. Если origin указывает на GitVerse, для команд GitHub CLI задай `GH_REPO=zamb124/agent-lab` через export. Проверь окружения командой `gh api repos/zamb124/agent-lab/environments --jq '.environments[].name'`. Один выпуск на ID одновременно. Секреты только из защищённого окружения, без печати значений.

## Android

На Mac установи Android Studio с JDK 21 и Android SDK либо задай `JAVA_HOME` и `ANDROID_HOME`. Нужен fastlane. Платформы — `sdkmanager "platforms;android-36" "build-tools;35.0.0"`. GitHub Environment `mobile-<product>-android` для каждого продукта. Проверь имена через `gh secret list --env "mobile-$PRODUCT-android"`.

- Подпись — `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`.
- FCM — `ANDROID_GOOGLE_SERVICES_JSON_BASE64` для нужного пакета. Play — `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON_BASE64`.

На Mac [internal.sh](../../../mobile/scripts/internal.sh) использует `~/.android-keys/<applicationId>/upload.p12`, `upload.password` и проверяет подпись по `upload-certificate.pem`. Для `internal` установлен fastlane. Ключ по умолчанию — `~/.android-keys/linnex-mobile-releases/play-testing.json`, для замены задай абсолютный путь в `PLAY_JSON`. У Linnex Play Testing есть только чтение и тестовые выпуски двух приложений. Локальный скрипт не добавляет конфиг FCM. Для push настрой соответствующий профиль CI.

На новом Mac восстанови из защищённой копии каталоги обоих пакетов и `linnex-mobile-releases` внутри `~/.android-keys/`. Ключи, пароли и JSON держи вне репозитория. Если копии нет, для Play API выпусти новый JSON аккаунта Linnex Play Testing. Для утраченного ключа загрузки используй [сброс в Play](setup.md#google). Сравни Upload key certificate в Play с локальным PEM. При ошибке прав проверь доступ сервисного аккаунта к конкретному пакету и треку.

Из корня после попадания workflow в основную ветку. Для первого AAB оставь `upload_to_play=false`, возьми артефакт из Actions. Для следующего билда после настройки Console укажи `true`.

```bash
gh workflow run mobile-android-build.yml -f product="$PRODUCT" -f version="$VERSION" \
  -f build="$BUILD" -f upload_to_play=false -f release_track=internal -f release_status=completed
```

Проверь результат job и номер в треке. Для приложения в статусе Draft используй `release_status=draft`. Для тестеров нужен опубликованный тестовый релиз. После теста продвигай тот же versionCode через [supply](https://docs.fastlane.tools/actions/supply/) с JSON сервисного аккаунта из CI. Укажи исходный трек в `SOURCE_TRACK`, например `internal` или `alpha`. При необходимости сначала пройди закрытый трек. Для автоматического выпуска после ревью отключи managed publishing.

```bash
package=$(node -p 'require("./mobile/config/products.json")[process.env.PRODUCT].android')
fastlane supply --package_name "$package" --json_key "$PLAY_JSON" --track "$SOURCE_TRACK" \
  --version_code "$BUILD" --track_promote_to production --track_promote_release_status completed \
  --skip_upload_apk --skip_upload_aab --skip_upload_metadata --skip_upload_images --skip_upload_screenshots --skip_upload_changelogs
```

## RuStore

Для текущего пакета открой [версии RuStore](SKILL.md) и следуй [проверке APK](rustore.md). В Android workflow режим `release_track=rustore` с `upload_to_play=true` получает подпись для APK без выпуска в трек. Отдельный режим правки карточки `draft_listing=rustore` требует `upload_to_play=false` и трека Play (`internal`, `alpha`, `beta`, `production`). [Доступ и ограничения](../../../mobile/docs/ASO.md#доступ-к-rustore) действуют и локально. Отдельный ключ доступа к RuStore не заменяет подпись APK.

## iOS

На новом Mac открой Xcode → Settings → Accounts. Войди под аккаунтом разработчика, проверь команду `MLL2V8KTV4` и действующую подпись в Keychain. Проект использует Automatic Signing. При истечении сертификата обнови его в Xcode. Для локальной отправки с активной учётной записью Xcode ключ API необязателен.

[internal.sh](../../../mobile/scripts/internal.sh) требует macOS с Xcode 26+, SDK 26+, CocoaPods и активным аккаунтом Xcode. В CI задай `ASC_P8` (абсолютный путь), `ASC_KEY_ID` и `ASC_ISSUER_ID`. Нужны права на provisioning и подпись. Проверь Team. Отдельного iOS workflow нет. Для публичного выпуска `ASC_JSON` — путь к [JSON fastlane](https://docs.fastlane.tools/app-store-connect-api/) с полями key_id, issuer_id и key из того же P8.

В режиме `internal` Xcode загружает архив в App Store Connect. Для Linnex Internal включена автоматическая раздача. При изменении криптографии пересмотри `ITSAppUsesNonExemptEncryption` в `mobile/ios/App/App/Info.plist`.

Дождись завершения обработки сборки в App Store Connect. При наличии ASC API проверь статус VALID. В TestFlight → Internal Testing → Linnex Internal → Builds проверь **Testing** у нужного номера. Общая таблица iOS может одновременно показывать Ready to Submit. В Testers различай Invited и Installed. Для внутреннего тестирования на этом остановись.

Только для публичного выпуска из корня репозитория проверь export compliance и метаданные версии. Обнови витрину через [deliver](https://docs.fastlane.tools/actions/upload_to_app_store/). Для отправки проверенного билда с уже заполненной витриной выполни в том же окружении.

```bash
bundle=$(node -p 'require("./mobile/config/products.json")[process.env.PRODUCT].ios')
fastlane run upload_to_app_store api_key_path:"$ASC_JSON" app_identifier:"$bundle" \
  app_version:"$VERSION" build_number:"$BUILD" skip_binary_upload:true skip_metadata:true \
  skip_screenshots:true force:true submit_for_review:true automatic_release:true
```

## Контроль

Автоматизируй проверку входа, выбора компании, возврата в нужный экран, push, ссылок и основного сценария на устройстве. После отправки отслеживай версию в ASC и Play Console до доступности в выбранных странах. Повтор после сбоя сначала ищет загруженный номер. При отказе зафиксируй причину, при сбое раскатки останови поэтапный выпуск и выпусти исправление с новым номером. Новое соглашение, проверка личности или обязательные тестеры требуют участия людей.
