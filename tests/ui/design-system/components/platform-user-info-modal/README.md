# User Info Modal

`platform-user-info-modal` импортируется из `@platform/lib/components/platform-user-info-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-user-info-modal.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-user-info-modal.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для пользователя информации модального окна. Реализация строит интерфейс на `img` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-user-info-modal` для пользователя информации модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-user-info-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-user-info-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `userId`.
- Внутренние состояния рендера: `_roles`, `_rolesDirty`, `_sharedChannels`, `_sharedChannelsLoading`, `_sharedChannelsError`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `img`, `form`, `input`, `textarea`, `select`, `a`, `platform-user-chip`, `button`, `platform-icon`, `platform-button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Профиль AI-сотрудника и переход к куратору](../../../../frontend_core/browser/components/platform-user-info-modal.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-user-info-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-user-info-modal.spec.ts
uv run pytest tests/ui/design-system/components/platform-user-info-modal/playwright.spec.py -v
```
