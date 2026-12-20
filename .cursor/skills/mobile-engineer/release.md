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

## Перед публичной подачей

- В Android вложения выбираются через системное окно WebView. Проверь итоговый манифест AAB на отсутствие широкого доступа к фото, видео, аудио и общему хранилищу. Для разового прикрепления медиа не подавай декларацию о постоянном доступе ко всей галерее. Проверь прикрепление на эмуляторе. Если Play всё ещё требует декларацию, открой «Посмотреть наборы App Bundle и APK-файлы». Проверь версии во всех активных треках, включая внутренний.
- Для обоих приложений проверь карточки App Privacy и Data safety по текущей сборке, SDK и политике. Отдельно проверь доступность жалоб на ответы ИИ. Не обещай функции, которых нет в рабочей версии.
- В Play Console открой «Мониторинг и улучшение → Правила и программы → Контент приложения». Сверь рекламный идентификатор с итоговым AAB и SDK. Для совпадающих практик выгрузи актуальную анкету Data safety в CSV, сохрани исходные ответы каждой карточки и проверь предпросмотр после импорта. [Запись через API](https://developers.google.com/android-publisher/api-ref/rest/v3/applications/dataSafety) требует отдельных прав. Если сервер вернул 403, используй импорт в консоли. Перед отправкой проверь «Обзор публикации».
- Для Google Play смотри условия именно на панели приложения. Если требуется закрытое тестирование, собери не менее 12 участников на 14 дней подряд **для каждого пакета**. Срок идёт с момента подключения достаточного числа участников. Внутренний трек его не заменяет. После теста подай заявку на доступ к рабочему треку с фактическими отзывами и исправлениями.
- Для материкового Китая в Apple проверь документы Security Assessment и AIGC до включения региона. Отдельно сверяй Гонконг, Макао и Тайвань.

## Запросы об удалении аккаунта

1. До подачи разверни миграцию shared 0032, frontend и общую статику обоих приложений. Проверь форму «Удалить аккаунт» в собственном профиле и без входа на https://linnex.io/support. На тестовом стенде проверь отправку, повторный запрос и получение в очереди. Не отправляй пробные обращения от имени пользователей.
2. Дежурный администратор компании system проверяет `GET /frontend/api/deletion-requests?limit=50&offset=0`. Очередь общая для всех приложений. Ответ 202 означает приём обращения. Любой введённый адрес считай неподтверждённым. Не раскрывай данные или наличие аккаунта обратившемуся.
3. Подтверди владельца через канал связи, подтверждённый для этого аккаунта до обращения. Не запрашивай пароль или код входа. Если это единственный владелец компании, согласуй передачу прав до удаления. При сомнениях оставь обращение открытым.
4. После подтверждения обработай удаление общего аккаунта и персональных данных во всех сервисах с учётом обязательных сроков из политики, проверь отзыв сессий, уведомь владельца. Данные других людей и компаний не удаляй. При отказе владельца от запроса прекрати обработку.
5. Только после завершения или подтверждённого отзыва закрой обращение через `POST /frontend/api/deletion-requests/close` с телом `{"request_id":"<идентификатор из очереди>"}`. Этот вызов удаляет только запись очереди. Пока сквозная обработка не проверена командой, не отмечай выполнение требований магазина.

## Контроль

Автоматизируй проверку входа, выбора компании, возврата в нужный экран, push, ссылок и основного сценария на устройстве. После отправки отслеживай версию в ASC и Play Console до доступности в выбранных странах. Повтор после сбоя сначала ищет загруженный номер. При отказе зафиксируй причину, при сбое раскатки останови поэтапный выпуск и выпусти исправление с новым номером. Новое соглашение, проверка личности или обязательные тестеры требуют участия людей.
