# Bottom Sheet

`platform-bottom-sheet` импортируется из `@platform/lib/components/layout/platform-bottom-sheet.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-bottom-sheet.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для нижней панели. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-bottom-sheet` для нижней панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-bottom-sheet.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-bottom-sheet` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `open`, `closing`, `snap`, `heading`, `dismissible`.
- Внутренние состояния рендера: `_sheetId`, `_sheetKind`, `_dragOffset`, `_dragging`.
- Публичные методы: `renderBody`, `renderHeader`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

В стенде `default` открыта панель фильтров заказов. В приложении зарегистрируйте вид панели и вызовите `openBottomSheet` из компонента-владельца. Стек управляет `open` и `closing`. Задайте название диалога через `heading` и выберите половину или всю высоту через `snap`.

## Клавиатура и доступность

У нативной кнопки закрытия есть доступное имя. Escape и системный возврат получает верхний слой. При `dismissible=false` кнопка и подсказка перетаскивания скрыты. Предусмотрите явный способ завершить задачу. L1 проверяет обе политики и закрытие доступной панели пробелом.

## Мобильные устройства

Закрыть панель можно без перетаскивания. Цель кнопки закрытия составляет 48 CSS px. Проверьте прокрутку с открытой клавиатурой и отступы от системных краёв.

## Короткий пример

```ts
this.openBottomSheet('platform.service_switcher')
```

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-sheet/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet/playwright.spec.py -v
```
