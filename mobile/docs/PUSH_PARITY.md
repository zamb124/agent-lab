# Уведомления Linnex

Домен выбирает пользователя, учитывает его настройки и один раз вызывает `notify_user`. В `Notification` укажи `service`, `type`, заголовок, текст и внутренний `action_url`. Уведомления для всей компании через `notify_company` остаются в интерфейсе.

## Как выбирается приложение

Единый [каталог](../config/products.json) читают сборка и сервер. Ключ записи — продукт, `ios` и `android` — его идентификаторы. `push.routes` содержит `service/kind`, `service/*` или `*` для общей оболочки. Сервер выбирает все подходящие профильные подписки отдельно на каждой ОС. Если их нет, использует общую оболочку на этой ОС. Web и PWA получают персональные события параллельно.

| Событие | Web и PWA | На ОС есть Linnex и Agents | Только Linnex | Только Agents |
|---|---|---|---|---|
| `flows/task_completed` | Да | Agents | Linnex | Agents |
| `crm/crm_task_updated` | Да | Linnex | Linnex | — |

Для исключений задай `Notification.push_products`. Список `["agents", "web"]` ограничит системные баннеры, `["*"]` выберет все подписки, `[]` оставит только интерфейс. По умолчанию работают маршруты. Адресация не выдаёт права на данные. Центр уведомлений общий для авторизованного пользователя.

## Новый продукт

1. Добавь профиль в каталог. Выбери уникальные ID на каждой ОС, вход, название, иконки и маршруты. Выполни `make mobile-test` и пересобери сервер с каталогом.
2. `push.provider = "default"` использует настройки `push` сервера. Для отдельной команды Apple или проекта Firebase укажи имя и создай `push.native_providers.<имя>` с собственными параметрами APNs и FCM. Неизвестный профиль не получает ключи соседнего приложения.
3. **iOS** — включи Push Notifications для каждого App ID. Проверь entitlement подписанной сборки, доступ ключа APNs к каждому topic и параметры `apns_team_id`, `apns_key_id`, `apns_private_key`. Для TestFlight и App Store укажи `apns_use_sandbox=false`, для разработки — `true`. `push.apns_bundle_id` задаёт основное приложение для подписок без ID.
4. **Android** — зарегистрируй package в Firebase. Положи клиентский файл в `~/.android-keys/<package>/google-services.json` или задай `ANDROID_GOOGLE_SERVICES_JSON_BASE64` в окружении продукта. Серверу передай `fcm_credentials_json` от сервисного аккаунта того же проекта. Ключ Play для этого не подходит. Сборка с `REQUIRE_PUSH=1` остановится без файла.
5. **Web и PWA** — настрой `push.enabled`, пару VAPID и email. Подписка браузера и установленной PWA с одним endpoint обновляет одну запись.

## Проверка

- `make mobile-push-check` проверяет локальную конфигурацию всех профилей. Для одного добавь `PRODUCT=agents`. Проверка не отправляет сообщения.
- На устройстве войди в аккаунт и нажми колокольчик. Клиент регистрирует установку через `POST /<service>/api/push/subscribe`. При следующем входе обновит токен. При выходе привязка этой установки снимается.
- `POST /<service>/api/push/test-send` с телом `{}` от тестового пользователя проверяет все его подписки. `sent_to_devices` означает принятие провайдером. Проверь `failed`, `skipped`, `expired_subscriptions` и отдельно получение на устройстве.
- Оставь браузер открытым, сверни приложения и заверши задачу Flows. Сверь таблицу, открой баннер и проверь переход в сессию. Повтори без Agents.

## Доставка

Один `event_id` связывает центр через Centrifugo и баннер. Группа `realtime` читает `platform:events` в фоне. Она пропускает события старше часа. Движок записывает в Redis результат для каждой подписки, повторяет сбои через механизм группы и отправляет исчерпавшие попытки события в `platform:events:dlq`. Между принятием провайдером и записью результата возможен повтор. Произвольные `data` и `actions` остаются на платформе.

Справочники — [Capacitor](https://capacitorjs.com/docs/apis/push-notifications), [ответы APNs](https://developer.apple.com/documentation/usernotifications/handling-notification-responses-from-apns), [ошибки FCM](https://firebase.google.com/docs/cloud-messaging/error-codes).

## Production

При обычном релизе Helm сохраняет ключи из кластера. При ротации на существующем кластере без `POSTGRES_PASSWORD` передай в `make prod` пути `PUSH_FCM_CREDENTIALS_FILE` и/или `PUSH_APNS_PRIVATE_KEY_FILE` вместе с `PUSH_APNS_KEY_ID`, `PUSH_APNS_TEAM_ID`. Дополнительные профили передавай через `PUSH_NATIVE_PROVIDERS_FILE` в формате JSON. Файлы храни вне Git.

`VERIFY_PUSH=1 bash deploy/scripts/check-push.sh` проверяет конфигурацию, подпись APNs и запрос FCM с `validate_only`. Доставку проверяй отдельно на устройстве после входа и разрешения уведомлений.
