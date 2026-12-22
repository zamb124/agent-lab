# Bottom Sheet Stack

`platform-bottom-sheet-stack` импортируется из `@platform/lib/components/platform-bottom-sheet-stack.js`. Источник контракта: `core/frontend/static/lib/components/platform-bottom-sheet-stack.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-bottom-sheet-stack.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для нижней панели стека.

## Когда использовать

- Используйте `platform-bottom-sheet-stack` для нижней панели стека; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-bottom-sheet-stack.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-bottom-sheet-stack` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Реализация не объявляет собственных реактивных свойств.
- Реализация не отправляет собственных DOM-событий.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-bottom-sheet-stack.spec.ts`](../../../../frontend_core/browser/components/platform-bottom-sheet-stack.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-bottom-sheet-stack');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-bottom-sheet-stack.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet-stack/playwright.spec.py -v
```
