# Spinner

`platform-spinner` импортируется из `@platform/lib/components/platform-spinner.js`. Источник контракта: `core/frontend/static/lib/components/platform-spinner.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Общий индикатор загрузки показывает логотип Linnex. В компактных кнопках вместо логотипа виден контрастный круговой индикатор.

## Когда использовать

- Используйте `platform-spinner` для индикатора загрузки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-spinner.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-spinner` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `size`, `text`, `fullscreen`, `overlay`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `img`, `span`.

## Варианты и состояния

- `default` использует `size="md"` и подпись.

- Размеры `xs`, `sm`, `md`, `lg`, `xl` соответствуют 32, 40, 48, 64 и 96 px. Допустим положительный размер в пикселях. Ниже 32 px виден круг в цвет текста.

Контрактные проверки:

- В режиме уменьшенного движения логотип неподвижен. Подпись получает `role="status"`. Без подписи логотип декоративный.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-hidden`.

## Мобильные устройства

В реализации есть responsive-правила: `(prefers-reduced-motion: reduce)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-spinner');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-spinner/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-spinner/playwright.spec.py -v
```
