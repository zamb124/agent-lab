---
name: mobile-engineer
description: "Разработка и выпуск Linnex и Linnex Agents на iOS и Android. Использовать для mobile/**, Capacitor, продуктовых вариантов, подписей, TestFlight, App Store Connect, Google Play Console, RuStore и автоматизации публикации."
---

# Мобильные приложения

Одна оболочка Capacitor 8, профили в `mobile/config/products.json`. Правила → `mobile.mdc`. UI живёт в `core/frontend` и `apps/*/ui`.

| Профиль | Вход | iOS | Android |
|---|---|---|---|
| `linnex` · Linnex | `/` → рабочее пространство | [io.linnex.app](https://appstoreconnect.apple.com/teams/f48c7aa0-6623-45d1-8434-50d0266c565b/apps/6847119056/testflight/groups/8a0e95e1-72ae-47a0-93bd-04d71ad4eb63/builds) | [io.linnex.app](https://play.google.com/console/u/0/developers/6151848180592736650/app/4974306467321407544/tracks/4700949289510764442) |
| `agents` · Linnex Agents | вход → `/flows/` | [io.linnex-agents.app](https://appstoreconnect.apple.com/teams/f48c7aa0-6623-45d1-8434-50d0266c565b/apps/6847119804/testflight/groups/f284fb9b-a6a8-464f-8e37-5c5937ee1779/builds) | [io.linnex.agents.app](https://play.google.com/console/u/0/developers/6151848180592736650/app/4974227128740244377/tracks/4701146552546527998) |

## Новое приложение

1. Добавь профиль в [каталог](../../../mobile/config/products.json) по [инструкции](../../../mobile/docs/DISCOVERY.md#как-добавить-приложение). Укажи ID, подписи, push, домены, маршруты и магазины.
2. Свои иконки и заставки положи в `mobile/config/<профиль>/{ios,android}`, сохрани пути PNG нативного проекта и добавь файлы в Git. По умолчанию используются общие ресурсы.
3. Запусти `make mobile-test`. До выпуска выложи сайт и проверь привязки через `uv run python -m scripts.seo.mobile_stores`. Ссылки появятся автоматически после подтверждения публикации.

## Push

[Каналы и проверка](../../../mobile/docs/PUSH_PARITY.md) · `make mobile-push-check` проверяет настройки без отправки. Для проверки локальных файлов релиза используй `make mobile-push-check PUSH_PROFILE=production`. Ключ APNs и `firebase.json` лежат в `~/.config/linnex/push/production/`. Проект [Linnex](https://console.firebase.google.com/project/linnex-83bc2/overview) общий для обеих Android-сборок. Внутренний релиз требует FCM. На кластере проверь `VERIFY_PUSH=1 bash deploy/scripts/check-push.sh`. Меняешь каталог — обнови сервер и сборку. Домен публикует только `notify_user`.

## Разработка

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
3. `mobile-build` проверяет сборку локально. `mobile-internal` сам собирает заново и отправляет тестировщикам. Для обновления достаточно второй команды.

```bash
make mobile-build PRODUCT=agents PLATFORM=ios VERSION=1.0.1 BUILD=3
make mobile-internal PRODUCT=agents PLATFORM=ios VERSION=1.0.1 BUILD=3
```

4. Проверь именно отправленный номер. Apple → Linnex Internal → Builds → **Testing**. При статусе **Invited** открой письмо на iPhone и прими приглашение для каждого приложения. Play → **Доступен внутренним тестировщикам**. Список Linnex Internal общий для обоих приложений. Для доступа к одному создай отдельный список. Установка Android под приглашённым аккаунтом — [Linnex](https://play.google.com/apps/internaltest/4700949289510764442) и [Agents](https://play.google.com/apps/internaltest/4701146552546527998).
5. Запиши в отчёт ID, версию, номер, ссылку и статус либо блокер. При обрыве проверь, принял ли стор номер, прежде чем повторять отправку.

[Первичная настройка](setup.md) · [Подпись, CI и публичный выпуск](release.md) · [RuStore и закрытая альфа](rustore.md).

`ru.humanitec.app` исключён из релизов обоих сторов.
