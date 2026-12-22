# Icon

`platform-icon` импортируется из `@platform/lib/components/platform-icon.js`. Источник контракта: `core/frontend/static/lib/components/platform-icon.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-icon.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для иконки.

## Когда использовать

- Используйте `platform-icon` для иконки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-icon.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-icon` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `name`, `imageUrl`, `size`, `filled`, `colored`, `fileIcon`.
- Реализация не отправляет собственных DOM-событий.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Проверены общий запрос значка, смена кэшированного изображения и кнопка с декоративным SVG. При загрузке SVG сохраняются размеры глифа и кнопки.

## Клавиатура и доступность

У декоративного значка задайте `aria-hidden="true"`, а имя передайте действию. Для `platform-button` достаточно `icon` и содержательного `aria-label`. Для загруженного логотипа используйте `imageUrl` отдельно от `name` и `fileIcon`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-icon');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-icon.spec.ts
uv run pytest tests/ui/design-system/components/platform-icon/playwright.spec.py -v
```
