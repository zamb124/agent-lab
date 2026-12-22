# Island

`platform-island` импортируется из `@platform/lib/components/layout/platform-island.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-island.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-island.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для контентной области. Реализация строит интерфейс на `platform-spinner` и связанных дочерних элементах.

## Когда использовать

- В приложениях вызывайте `PlatformApp.renderIsland()`. Базовый класс подключает компонент и задаёт общую геометрию.
- Режим `md` задаёт стандартные внутренние поля. Для карты или чата с собственной прокруткой передайте `padding: 'none'` и `contentNoScroll: true`.

## Когда не использовать

- Не используйте `platform-island` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `padding`, `safeBottom`, `contentNoScroll`, `loading`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-spinner`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Оформление общей поверхности](../../../../frontend_core/browser/components/platform-island.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-hidden`.

## Мобильные устройства

До 767 px включительно остров занимает всю ширину без рамки, тени и скруглений. Режим `md` сохраняет внутренние поля с учётом безопасной области экрана. Режимы `desktop` и `none` убирают их.

## Короткий пример

```js
const element = document.createElement('platform-island');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-island.spec.ts
uv run pytest tests/ui/design-system/components/platform-island/playwright.spec.py -v
```
