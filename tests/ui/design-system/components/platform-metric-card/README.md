# Metric Card

`platform-metric-card` импортируется из `@platform/lib/components/platform-metric-card.js`. Источник контракта: `core/frontend/static/lib/components/platform-metric-card.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/progress.spec.ts`, `tests/frontend_core/browser/components/metric-card-label-tracking.spec.ts`.

## Назначение

Карточка связывает название показателя с числом, суммой или датой. Под значением можно показать пояснение или шкалу лимита.

## Когда использовать

Для одного показателя достаточно подписи и значения. Для сводки поместите карточки в CSS Grid и добавьте каждой атрибут `grouped`. В каждой строке числа выровняются по самой высокой подписи. Если все подписи короткие, они займут одну строку.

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

- Вариант `default` в манифесте показывает число заявок за неделю.
- Атрибут `density="compact"` сохраняет исходный регистр подписи. Вместе с `grouped` он уменьшает отступы для плотных сводок.
- При снятии `displayValue` снова показывается число. Слот сохраняет индикатор прогресса.

## Клавиатура и доступность

Карточка не добавляет остановку при навигации клавишей Tab. При обновлении значения строка получает `aria-busy="true"`.

## Мобильные устройства

Для сетки с автоматическим переносом используйте `metricGrid` из `@platform/lib/styles/shared/metric.styles.js`. Ширину колонки ограничивает доступное место. Длинные значения и подписи могут занимать несколько строк.

## Короткий пример

```js
const element = document.createElement('platform-metric-card');
element.label = 'Заявки за неделю';
element.value = 128450;
element.locale = 'ru';
container.append(element);
```

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/progress.spec.ts tests/frontend_core/browser/components/metric-card-label-tracking.spec.ts
uv run pytest tests/ui/design-system/components/platform-metric-card/playwright.spec.py -v
```
