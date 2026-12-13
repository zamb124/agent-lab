# Авторизация покупателя по телефону

`platform-customer-auth` импортируется из `@platform/lib/components/platform-customer-auth.js`. Источник контракта: `core/frontend/static/lib/components/platform-customer-auth.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для покупателя аутентификации. Контрактный тест подтверждает: open() → phone step; no session → no auto-confirm.

## Когда использовать

- Используйте `platform-customer-auth` для покупателя аутентификации; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-customer-auth.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-customer-auth` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `apiBase`, `companyId`, `locale`, `colorScheme`.
- Внутренние состояния рендера: `_opened`, `_resolvedTheme`, `_step`, `_phone`, `_methods`, `_challenge`, `_challengeId`, `_code`, `_error`, `_busy`, `_deepLink`, `_oauthUrl`, `_resendIn`.
- Публичные методы: `close`.
- DOM-события из реализации: `customer-auth-cancelled`, `customer-authenticated`.
- Значимые элементы шаблона: `platform-customer-auth`, `button`, `input`, `img`.

## Варианты и состояния

- `default` — `api-base` = `"/customer-auth-emu"`, `company-id` = `"cmp_emu"`; сценарии: `render`, `interaction`.
- `dark` — `api-base` = `"/customer-auth-emu"`, `company-id` = `"cmp_emu"`, `theme` = `"dark"`; сценарии: `render`.

Контрактные проверки:

- open() → phone step; no session → no auto-confirm.
- open() с живой сессией → customer-authenticated сразу.
- невалидный телефон → error_code_invalid_phone в .err.
- methods: все провайдеры в порядке приоритета, ru-лейблы.
- sms: code step → wrong code → error → right code → authenticated.
- attempts_exceeded: >5 неверных кодов → ошибка.
- emulator (ui=auto) → авто verify direct → customer-authenticated.
- emulator auto + чужой номер → provider_mismatch → ошибка.
- awaiting_contact → внешнее подтверждение → poll → done.
- telegram_contact → awaiting_contact + deep link кнопка.
- back: methods → phone → methods сохраняет номер.
- close() → customer-auth-cancelled.
- overlay click → cancelled + лист закрылся.
- locale=en → английские лейблы.
- oauth method кнопка вызывает /method → awaiting_oauth.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`, `Enter`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, `aria-modal`, `aria-label`, role `dialog`.

## Мобильные устройства

В реализации есть responsive-правила: `(min-width: 560px)`, `(prefers-reduced-motion: reduce)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-customer-auth');
element["api-base"] = "/customer-auth-emu";
element["company-id"] = "cmp_emu";
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-customer-auth/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-customer-auth/playwright.spec.py -v
```
