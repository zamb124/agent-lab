# Sparkline

`platform-sparkline` импортируется из `@platform/lib/components/platform-sparkline.js`. Источник контракта: `core/frontend/static/lib/components/platform-sparkline.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для спарклайна.

## Когда использовать

- Используйте `platform-sparkline` для спарклайна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-sparkline.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-sparkline` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `locale`, `points`, `stroke`, `fill`, `emptyLabel`.
- Реализация не отправляет собственных DOM-событий.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Одиночное значение видно как точку. `null` разрывает линию. Доступная подпись перечисляет значения по порядку.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `role`, `aria-hidden`, role `img`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-sparkline');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sparkline/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sparkline/playwright.spec.py -v
```
