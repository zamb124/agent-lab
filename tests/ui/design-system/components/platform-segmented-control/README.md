# Segmented Control

`platform-segmented-control` импортируется из `@platform/lib/components/platform-segmented-control.js`. Источник контракта: `core/frontend/static/lib/components/platform-segmented-control.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-segmented-control.spec.ts`.

## Назначение

Переключает один параметр между взаимоисключающими вариантами. Выбранный сегмент сохраняет цвет и приподнятый край. При наведении мышью меняется фон, при нажатии появляется внутренняя тень. Положение текста и площадь кнопки остаются прежними.

## Когда использовать

- Используйте `platform-segmented-control` для сегментированного переключателя; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-segmented-control.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-segmented-control` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `items`, `density`, `iconOnly`, `fullWidth`, `orientation`, `ariaLabel`, `renderIcon`.
- Для каждого варианта передайте уникальное `value` и понятное `title` или `label`.
- DOM-события из реализации: `change`, `segment-close`.
- Значимые элементы шаблона: `platform-icon`, `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Проверены выбор, пропуск недоступных вариантов, фокус по обеим осям и в RTL, закрытие сегмента и фирменные значки.

## Клавиатура и доступность

Стрелки вдоль оси группы переводят фокус и выбор на соседнюю доступную кнопку по кругу. Home и End выбирают первую и последнюю доступные кнопки. В RTL учитывается визуальное направление. Tab достигает всех доступных кнопок, включая закрытие. Выбор виден в `aria-pressed`. При смене значения приходит один `change`.

## Мобильные устройства

При грубом указателе или без наведения у каждой команды есть область минимум 48 × 48 CSS px. Узкую горизонтальную группу можно прокрутить.

## Короткий пример

```js
const element = document.createElement('platform-segmented-control');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-segmented-control.spec.ts
uv run pytest tests/ui/design-system/components/platform-segmented-control/playwright.spec.py -v
```
