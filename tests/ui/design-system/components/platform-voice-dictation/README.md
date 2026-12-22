# Voice Dictation

`platform-voice-dictation` импортируется из `@platform/lib/components/platform-voice-dictation.js`. Источник контракта: `core/frontend/static/lib/components/platform-voice-dictation.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-voice-dictation.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для голосового ввода. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-voice-dictation` для голосового ввода; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-voice-dictation.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-voice-dictation` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `disabled`, `language`, `companyId`, `density`.
- Внутренние состояния рендера: `_phase`.
- DOM-события из реализации: `transcribed`.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Запрет записи и получение распознанной речи](../../../../frontend_core/browser/components/platform-voice-dictation.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-voice-dictation');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-voice-dictation.spec.ts
uv run pytest tests/ui/design-system/components/platform-voice-dictation/playwright.spec.py -v
```
