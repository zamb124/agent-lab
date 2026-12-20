# Calendar Modal

`platform-calendar-modal` импортируется из `@platform/lib/components/platform-calendar-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-calendar-modal.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Модальное окно открывает календарь Core. Сетка, навигация по датам и форма встречи общие для всей платформы.

## Когда использовать

- Используйте `platform-calendar-modal` для календаря модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-calendar-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-calendar-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

Откройте весь календарь вызовом `this.openModal('platform.calendar')`. Внутри окна работает `<platform-calendar dismissible>`. Событие `dismiss` закрывает окно.

На странице встреч Sync подключите `@platform/lib/components/platform-calendar.js` и разместите `<platform-calendar meetings-only></platform-calendar>`. Сервер отбирает встречи по членству в каналах. Страница и модальное окно независимо загружают выбранные периоды.

## Варианты и состояния

Вариант `default` открывает окно. Тесты проверяют расположение и контраст событий в обеих темах, пересекающиеся встречи, навигацию и встроенную форму.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, `Backspace`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

До 767 пикселей календарь показывает один день и полосу недели. При выборе другого дня загруженной недели повторный запрос не нужен.

## Короткий пример

```ts
this.openModal('platform.calendar');
```

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
```
