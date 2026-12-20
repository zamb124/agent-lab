# Доступы и первый выпуск

Перед регистрацией сверь имя и ID с [каталогом](../../../mobile/config/products.json). Для одного приложения Bundle ID в Apple и applicationId в Google Play совпадают. У Linnex это `io.linnex.app`, у профильных приложений — `io.linnex.<ключ>.app`. Например, для Linnex Agents на обеих платформах используй `io.linnex.agents.app`. Выполни `make mobile-test` до создания карточек.

## Apple

1. В [Developer](https://developer.apple.com/account/) проверь срок Membership, Team и соглашения владельца. Для каждого Bundle ID зарегистрируй explicit App ID, Push Notifications и Associated Domains. Создай [карточку](https://developer.apple.com/help/app-store-connect/create-an-app-record/add-a-new-app/) в App Store Connect с отдельным SKU. [API создания карточек нет](https://developer.apple.com/documentation/appstoreconnectapi/apps).
2. Account Holder открывает [API](https://developer.apple.com/help/app-store-connect/get-started/app-store-connect-api/). Users and Access → Integrations → App Store Connect API → Team Key. Для релиза — App Manager, для управления подписью проверь отдельные права. Сохрани одноразовую загрузку P8, Key ID, Issuer ID. Ключи OAuth и APNs для этого не подходят.
3. На macOS проверь `security find-identity -v -p codesigning` и `xcrun --sdk iphoneos --show-sdk-version`. Для ручной подписи в CI нужны Apple Distribution с закрытым ключом (P12 и пароль) и App Store profile на каждый ID. Для автоматической → [выпуск](release.md). Developer ID Application служит macOS.
4. От имени ключа проверь `GET /v1/apps?filter[bundleId]=<id>` и список builds. Нужна ровно своя карточка. Права загрузки подтверждает принятый билд TestFlight.

## Google

1. В [Play Console](https://play.google.com/console/) проверь верификацию аккаунта, статус продавца и доступ к production. Создай две карточки. Для каждой подключи Play App Signing и загрузи первый подписанный AAB через Console. [Границы Publishing API](https://developers.google.com/android-publisher/edits).
2. Для новых приложений подготовь upload key и резервную копию вне Git. Для существующего пакета сравни SHA-256 с Upload key certificate в App integrity. Потерянный ключ восстанавливай через reset upload key.
3. Включи [Google Play Developer API](https://developers.google.com/android-publisher/getting_started) в Cloud, пригласи service account в Users and permissions. Выдай просмотр, выпуск на тестовые треки, для production — право выпуска в production, для витрины — управление карточкой. Проверь доступ к трекам каждого пакета и тестовую загрузку. Firebase JSON клиента и доступ к FCM прав публикации не дают.
4. Для [личных аккаунтов после 13.11.2023](https://support.google.com/googleplay/android-developer/answer/14151465) нужны 12 участников закрытого теста непрерывно 14 дней и заявка на production для каждого приложения. Internal testing этот этап не заменяет.

## Первый внутренний тест

- Обе карточки бесплатные. Основной язык — русский, второй — английский. Названия одинаковы в обеих локалях.
- TestFlight → Internal Testing → Linnex Internal → автоматическая раздача. Проверь статус Testing в Builds группы.
- Play Console → Внутреннее тестирование → Тестировщики → выбери Linnex Internal. В выпуске загрузи AAB именно этого пакета, укажи изменения в `<ru-RU>` и `<en-US>`. Далее → проверь ошибки → опубликуй во внутреннем треке. Проверь доступность для тестировщиков и ссылку вступления. Карточка и черновик доступа не дают.

## Перед ревью обеих витрин

- [Apple 4.2, 4.3](https://developer.apple.com/app-store/review/guidelines/) и [Google Spam](https://support.google.com/googleplay/android-developer/answer/9899034) — покажи самостоятельный сценарий Agents, отличимые экраны и пользу на телефоне. Смена иконки и URL даёт риск отклонения. [Capacitor](https://capacitorjs.com/docs/v8/config) относит `server.url` к live reload. Для магазина подготовь встроенный интерфейс в `www` и проверь работу без сети. Пустой HTML при отключении URL даст пустой экран.
- Для каждого ID проверь push на устройстве, APNs topic, FCM, возврат OAuth и открытие ссылок при двух установленных приложениях. На доменах `/.well-known/` нужны AASA с Team ID и Bundle ID, assetlinks.json с package и SHA-256 **Play app signing**. Раздели пути Flows и общего приложения. [Push](../../../mobile/docs/PUSH_PARITY.md).
- Подготовь отдельные тексты, иконки, скриншоты, поддержку, privacy URL, возраст, страны, цену, доступ ревьюера к демо-компании. Заполни App Privacy, export compliance, Data safety, рекламу и App access по фактическим SDK. Проверь покупки цифровых услуг, правила входа Apple и [удаление аккаунта](https://support.google.com/googleplay/android-developer/answer/10144311) в приложении и на сайте.
- Для ИИ проверь явное согласие на передачу персональных данных внешней модели, фильтрацию и [жалобу на ответ внутри приложения](https://support.google.com/googleplay/android-developer/answer/13985936). Описание Linnex → [Apple](../../../mobile/docs/APP_STORE_LINNEX.md), [Google](../../../mobile/docs/PLAY_LINNEX.md).

## RuStore

Сверь пакет и поле `ruStoreId` в каталоге. Для зарегистрированных приложений открывай [существующую карточку](SKILL.md). Первый APK, подпись, статус версии и доступ к API → [RuStore](rustore.md).
