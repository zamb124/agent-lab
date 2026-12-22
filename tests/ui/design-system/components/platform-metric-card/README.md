# Metric Card

`platform-metric-card` импортируется из `@platform/lib/components/platform-metric-card.js`. Источник контракта: `core/frontend/static/lib/components/platform-metric-card.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/progress.spec.ts`, `tests/frontend_core/browser/components/metric-card-label-tracking.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для метрики карточки. Реализация строит интерфейс на `platform-animated-number` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-metric-card` для метрики карточки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-metric-card.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-metric-card` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `label`, `value`, `displayValue`, `locale`, `tone`, `refreshing`.
- Для суммы с валютой или даты передайте готовую строку в `displayValue`. Значение `null` возвращает числовой режим. В основной слот поместите пояснение или индикатор прогресса.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-animated-number`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- При снятии `displayValue` снова показывается число. Слот сохраняет индикатор прогресса.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-metric-card');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/progress.spec.ts tests/frontend_core/browser/components/metric-card-label-tracking.spec.ts
uv run pytest tests/ui/design-system/components/platform-metric-card/playwright.spec.py -v
```
