# RuStore · Android

Оба профиля из [mobile-engineer](SKILL.md) сохраняют свои Android ID. Отдельный нативный проект не нужен.

Открой существующую карточку [Linnex](https://console.rustore.ru/apps/2063809249/versions) или [Linnex Agents](https://console.rustore.ru/apps/2063809252/versions). Число в адресе обозначает приложение. Для загрузки описания через API нужен ID конкретного черновика из списка версий. Сначала проверь его статус и имя пакета.

## APK из Google Play

Из корня на Mac укажи уже загруженный в Play `versionCode` вместо 1. Нужны [доступ к Play](release.md), JDK 21 и Android Build Tools 35.0.0.

```bash
make mobile-rustore-apk PRODUCT=linnex BUILD=1
make mobile-rustore-apk PRODUCT=agents BUILD=1
```

Результат в `~/Downloads/RuStore/`. Скрипт получает [универсальный APK](https://developers.google.com/android-publisher/api-ref/rest/v3/generatedapks/list) и проверяет подпись, пакет и номер. Для обновлений между магазинами сохраняй [сертификат подписи приложения](https://www.rustore.ru/help/developers/publishing-and-verifying-apps/app-publication/apk-signature). Локальный upload key служит для загрузки AAB в Play. Закрытые ключи в RuStore не передавай.

До модерации установи APK вне Play на чистом устройстве. Проверь [автозащиту Play](https://support.google.com/googleplay/android-developer/answer/10183279), запуск без перехода в Play, вход и работу без сервисов Google. Для Linnex проверь рабочее пространство, для Agents — Flows и диалог. [WebView](https://www.rustore.ru/help/users/start/installation-promotion-and-publication) с одним сайтом рискует не пройти проверку. Покажи работающие мобильные функции, проверь камеру, файлы и поведение без сети.

## Закрытая альфа

1. [Аккаунт разработчика](https://www.rustore.ru/help/developers/developer-account/registration-developer) → [Консоль](https://console.rustore.ru/). Владелец создаёт два бесплатных приложения.
2. Для каждого открой Тестирование → Альфа-тестирование → Альфа-версии → Загрузить версию. Выбери соответствующий APK.
3. [Карточка](https://www.rustore.ru/help/developers/publishing-and-verifying-apps/app-publication) — русский текст, краткое описание до 80 знаков, полное до 4000, категория, возраст, контакт, безопасность данных и разрешения. Нужны минимум 3 мобильных скриншота на приложение и непрозрачная иконка 512×512. Используй `mobile/screens/play_icon_512.png` и `mobile/config/agents/play_icon_512.png`. Предоставь проверяющему способ входа.
4. Отправь [альфу](https://www.rustore.ru/help/developers/publishing-and-verifying-apps/app-publication/testing/alpha-testing) на модерацию. Добавь VK ID каждого тестировщика в обе группы по согласованному списку. После одобрения проверь обе ссылки в приложении RuStore под приглашённым VK ID. У первой альфы веб-страница может вернуть 404.

## Автоматизация

Для [API публикации](https://www.rustore.ru/help/work-with-rustore-api/api-upload-publication-app) нужна хотя бы одна активная версия приложения. Владелец или администратор создаёт [ключ](https://www.rustore.ru/help/work-with-rustore-api/api-authorization-process) только для этих приложений и методов публикации. Храни приватный ключ вне Git. Цепочка — черновик → APK и медиа → модерация → проверка статуса → выпуск. Для [беты](https://www.rustore.ru/help/developers/publishing-and-verifying-apps/app-publication/testing/beta-testing) требуется публичный релиз. API документирует `testingType=BETA`, без него создаётся релиз. Для альфы используй консоль.
