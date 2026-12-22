---
name: mobile-engineer
description: "Разработка и выпуск Linnex и Linnex Agents на iOS, Android и ОС Аврора. Использовать для mobile/**, Capacitor, продуктовых вариантов, подписей, TestFlight, App Store Connect, Google Play Console, RuStore и автоматизации публикации."
---

# Мобильные приложения

При работе с платформой → `main.mdc` § Единый контракт действия.

При работе со временем → `database.mdc` § Время и часовые пояса. Сверь срок уведомления до и после смены зоны устройства и перезапуска, включая единицы нативного таймера.

Для iOS и Android используется Capacitor 8, для Авроры — Qt и Chromium WebView. Общие профили в `mobile/config/products.json`. Правила → `mobile.mdc`. UI живёт в `core/frontend` и `apps/*/ui`.

| Профиль | Вход | TestFlight | Google Play | RuStore Android |
|---|---|---|---|---|
| `linnex` · Linnex | `/` → рабочее пространство | [io.linnex.app](https://appstoreconnect.apple.com/teams/f48c7aa0-6623-45d1-8434-50d0266c565b/apps/6847119056/testflight/groups/8a0e95e1-72ae-47a0-93bd-04d71ad4eb63/builds) | [io.linnex.app](https://play.google.com/console/u/0/developers/6151848180592736650/app/4974306467321407544/tracks/4700949289510764442) | [Версии](https://console.rustore.ru/apps/2063809249/versions) |
| `agents` · Linnex Agents | вход → `/flows/` | [io.linnex.agents.app](https://appstoreconnect.apple.com/teams/f48c7aa0-6623-45d1-8434-50d0266c565b/apps/6849604780/testflight/groups/94da7b68-7d31-46ec-b99c-502f8d3351a2/builds) | [io.linnex.agents.app](https://play.google.com/console/u/0/developers/6151848180592736650/app/4974227128740244377/tracks/4701146552546527998) | [Версии](https://console.rustore.ru/apps/2063809252/versions) |

## Аврора

[План выпуска и проверки](../../../mobile/docs/AURORA.md) · [Консоль](https://console.rustore.ru/aurora-apps). Для каждой новой версии проверь фактический статус обеих карточек. Собирай через `mobile-build` с `PLATFORM=aurora`. Для эмулятора добавь `AURORA_TEST=1`. Не отправляй тестовую подпись в магазин. Для выпуска нужны сертификат компании и оба проверенных RPM. Карточка Авроры имеет UUID `auroraStoreId`. У Android числовой `ruStoreId`. Путь Android для подписи в Play и `ASO_DRAFT` к Авроре не применяются. Общие сценарии ниже проверяй на эмуляторе с учётом доступных возможностей. Явно указывай, какие проверки прошли в браузере вне эмулятора.

## Быстрый запуск

Контракт → `frontend.mdc` § PWA. Перед релизом запусти `npm run build:ui`, `make mobile-test` и `node --test mobile/scripts/ui-cache.test.ts`. Для теста нужны браузеры Chromium и WebKit из Playwright.

Сверь в выводе сборки размеры модуля запуска и основных бандлов frontend и flows. Учитываются все статические импорты. При превышении бюджета найди зависимости, которые нужны только при открытии конкретного раздела. Проверь сам раздел после переноса.

Для замера после `make test-up` запусти по очереди `LINNEX_SIM_LAUNCHES=5 make mobile-ios-company` и `LINNEX_SIM_LAUNCHES=5 make mobile-android-company`. В JSON каждого профиля смотри `repeat_composer`. Это медиана от команды запуска до готового поля ввода после перезапуска процесса без первого прогона. Если диапазон пересекает 1000 мс, повтори замер. Цифры симулятора и эмулятора указывай отдельно от телефонов.

1. На iPhone и Android открой профиль через обычный вход. После первого запуска дождись записи версии в Cache Storage. Открой тот же экран заново и проверь в инспекторе, что стартовые JS, CSS и шрифты пришли из Service Worker. Запросы HTML и авторизации должны доходить до сервера.
2. На стенде открой редактор, сохрани в нём незавершённый ввод и выложи другую сборку UI. Дождись проверки версии. Проверь сохранность ввода и новую версию при следующем открытии. Повтори с разрывом сети во время загрузки.
3. После изменения списка доменов проверь вход через системный браузер, возврат в приложение, переход на поддомен компании и внешнюю ссылку. Для iOS нужна новая сборка оболочки. [Устройство кеша](../../../mobile/README.md#быстрый-запуск).

## ASO

[Карточки и снимки](../../../mobile/docs/ASO.md) · [единый каталог](../../../mobile/config/aso.json). Для нового профиля с магазинами добавь обе локали под тем же ключом. `mobile-build` и `mobile-internal` автоматически готовят витрину выбранного продукта и ОС. Проверь `index.html`, сравни экраны с текущей сборкой. Не загружай внутренние запросы в магазины. Для загрузки черновиков используй [режим ASO_DRAFT](../../../mobile/docs/ASO.md#черновики) в `mobile-build`. В Play это временная сессия без commit, в RuStore только RU. Никогда не считай эти результаты публичным выпуском.

## Новое приложение

1. Добавь профиль в [каталог](../../../mobile/config/products.json) по [инструкции](../../../mobile/docs/DISCOVERY.md#как-добавить-приложение). Для обеих ОС укажи один ID `io.linnex.<ключ>.app` (основной Linnex — `io.linnex.app`). Числовой `appStoreId` берётся из своей карточки Apple. Проверь подписи, push, домены, маршруты и магазины.
2. Свои иконки и заставки положи в `mobile/config/<профиль>/{ios,android}`, сохрани пути PNG нативного проекта и добавь файлы в Git. По умолчанию используются общие ресурсы.
3. Запусти `make mobile-test`. До выпуска выложи сайт и проверь привязки через `uv run python -m scripts.seo.mobile_stores`. Ссылки появятся автоматически после подтверждения публикации.

## Push

- После изменений в регистрации таймера проверь [HTTP, PostgreSQL и дедупликацию Redis](../../../mobile/docs/PUSH_PARITY.md#регистрация-live-activity-через-api) через `LINNEX_SIM_PUSH=apns LINNEX_SIM_ACTIVITY=1 LINNEX_SIM_OPEN_TIMER=1 make mobile-ios-notification` после `make test-up`. После завершения таймера у той же установки должны остаться только ключи устройства.
- При изменении таймера выполни [проверку пакетов и журнала iOS](../../../mobile/docs/PUSH_PARITY.md#повтор-после-отмены-на-ios) через `make mobile-ios-timer-replay` и [повтор после отмены](../../../mobile/docs/PUSH_PARITY.md#повтор-после-отмены-на-android) через `make mobile-android-timer-replay` до проверки FCM. Версию задаёт владелец события в UTC. Повтор сохраняет её.
- При изменении действий проверь [«Открыть с таймером»](../../../mobile/docs/PUSH_PARITY.md#проверка-таймера-и-ограниченной-сети) с `LINNEX_SIM_OPEN_TIMER=1 LINNEX_SIM_ACTIVITY=1` на обеих ОС. Переход выполняет общий `notificationTarget`. Запуск таймера без открытия не должен вызывать переход. Проверка доставки на временную установку не подтверждает авторизацию пользователя.
- [Подключение и диагностика](../../../mobile/docs/PUSH_PARITY.md#firebase-test). Для тестов Android выполни `make mobile-firebase-test`, затем `make test-up` и `make mobile-android-notification`. Одна команда настройки создаёт отдельный проект и регистрирует оба приложения из каталога. Повторный запуск проверяет существующие файлы без выпуска нового ключа. Права отправки и получение на устройстве проверяй отдельно.
- Релизный профиль проверяй только явно через `make mobile-push-check PUSH_PROFILE=production`. Ключ APNs и `firebase.json` лежат в `~/.config/linnex/push/production/`. Проект [Linnex](https://console.firebase.google.com/project/linnex-83bc2/overview) общий для обеих релизных Android-сборок. Не копируй релизные ключи в тестовый профиль. Внутренний релиз требует FCM. На кластере проверь `VERIFY_PUSH=1 bash deploy/scripts/check-push.sh`. Меняешь каталог — обнови сервер и сборку. Домен публикует только `notify_user`.
- [Таймер и ограниченная сеть](../../../mobile/docs/PUSH_PARITY.md#проверка-таймера-и-ограниченной-сети) проверяются в обоих продуктах через `LINNEX_SIM_TIMER=1 LINNEX_SIM_SLOW=1 make mobile-ios-delivery` и `LINNEX_SIM_TIMER=1 make mobile-android-delivery`. Для [удалённого обновления](../../../mobile/docs/PUSH_PARITY.md#обновление-уже-запущенного-таймера) используй `LINNEX_SIM_ACTIVITY=1` с той же целью сборки. Передавай постоянный `timer_id` в общем `PushPresentation`. Не отправляй команды напрямую из доменного сервиса провайдеру. Для подписания iOS проверь профили обоих расширений `.NotificationService` и `.LiveTimer` каждого приложения.
- Для [пути от календаря через Realtime](../../../mobile/docs/PUSH_PARITY.md#проверка-от-календаря-до-устройства) используй `LINNEX_SIM_CALENDAR=1` с реальным APNs Sandbox или тестовым FCM. Календарь адресован Linnex. Не подменяй выбор продукта и не засчитывай прямую отправку провайдеру за проверку Realtime. Разделяй оригинал, встроенный JPEG и баннер только с текстом.
- При изменении превью повтори [проверки сети и кеша](../../../mobile/docs/PUSH_PARITY.md#проверка-таймера-и-ограниченной-сети) на обеих ОС. Для Android используй `LINNEX_SIM_CACHE=1` для перезапуска и восстановления или `LINNEX_SIM_ACTIVITY=1 LINNEX_SIM_INTERRUPT=1` для обрыва в первом баннере. Отличай тайм-аут до первого байта от обрыва во время получения картинки. Для остановки из Dynamic Island запусти `LINNEX_SIM_ACTIVITY=1 LINNEX_SIM_ISLAND=1 make mobile-ios-delivery` отдельно от проверки завершения с сервера.
- Обе нативные оболочки работают без приёма платежей. Баланс, использование и история доступны для чтения. Не добавляй покупку, пополнение, смену тарифа, переход на оплату из push или платёжные SDK.

## Разработка

Для каждого затронутого профиля Linnex и Linnex Agents запиши устройство, ОС и WebView. Пройди ввод с IME, поворот, системный выбор файла, отмену, pause/resume и повтор текущей ссылки. На Android проверь Back последовательно с клавиатурой, меню, формой и пустым стеком. На iOS проверь жест и его отмену. Сверь историю и число команд с `ui_components.mdc` § Плавающие слои. Приложи видео и укажи ограничения симулятора.

Из корня Git, Node 24 или 26. Для каждой пары создай чистый каталог. Последние два аргумента — версия и номер сборки, для разработки их можно опустить.

```bash
product=agents
os=ios
work=$(node mobile/scripts/prepare.ts "$product" "$os" 1.0.0 1) && cd "$work" || exit 1
npm ci && npm run "cap:${os}:sync" && npm run "cap:${os}:open"
```

- Меняй исходники в репозитории. Повтори подготовку после правки. В копию входят отслеживаемые Git файлы выбранной ОС и `www`. Конфиги push и ключи передавай отдельно.
- Agents ведёт в Flows через `/login?redirect_uri=…`. Проверь выбор компании, повторный вход, чат, запуск, подтверждение и результат задачи. Исполнение `local_*` остаётся на привязанном компьютере → `desktop.mdc`.
- Иконка Agents — `core/frontend/static/assets/service_logos/agents_logo.svg`. Ресурсы → `mobile/config/agents`, включая отдельный PNG для Google Play.

## Повторный выпуск

1. Из корня выполни `make mobile` и `make mobile-check`. После перерыва пройди [проверку доступов и требований](release.md). Карточки уже созданы, ссылки в таблице выше.
2. Для каждой пары выбери `PRODUCT=linnex|agents` и `PLATFORM=ios|android`. `VERSION` — версия для пользователя. `BUILD` — целое выше всех загруженных для этой пары. В примере замени оба значения.
3. `mobile-build` проверяет сборку локально. `mobile-internal` сам собирает заново и отправляет тестировщикам. На Android отправка через эту команду идёт только в Google Play internal. Для RuStore используй [режим сборки без разбиения APK](rustore.md) с тем же сертификатом. Проверь обновление на Android без Google Play и вход через «Демо» в оба продукта.

```bash
make mobile-build PRODUCT=agents PLATFORM=ios VERSION=1.0.1 BUILD=3
make mobile-internal PRODUCT=agents PLATFORM=ios VERSION=1.0.1 BUILD=3
```

4. Проверь именно отправленный номер. Apple → Linnex Internal → Builds → **Testing**. При статусе **Invited** открой письмо на iPhone и прими приглашение для каждого приложения. Play → **Доступен внутренним тестировщикам**. Список Linnex Internal общий для обоих приложений. Для доступа к одному создай отдельный список. Установка Android под приглашённым аккаунтом — [Linnex](https://play.google.com/apps/internaltest/4700949289510764442) и [Agents](https://play.google.com/apps/internaltest/4701146552546527998).
5. Запиши в отчёт ID, версию, номер, ссылку и статус либо блокер. При обрыве проверь, принял ли стор номер, прежде чем повторять отправку.

[Первичная настройка](setup.md) · [Подпись, CI и публичный выпуск](release.md) · [RuStore и закрытая альфа](rustore.md).
