# Services Launcher

`platform-services-launcher` импортируется из `@platform/lib/components/platform-services-launcher.js`. Источник контракта: `core/frontend/static/lib/components/platform-services-launcher.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Назначение

Компонент показывает доступные сервисы компании. Каталог платформы задаёт порядок по умолчанию, названия, значки и адреса. Панель передаёт состояние сервисов из общей операции.

## Когда использовать

- Используйте `platform-services-launcher` для сервисов каталога; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-services-launcher.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-services-launcher` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `layout`, `navigateMode`, `healthByServiceId`, `disabledById`, `includeServiceIds`.
- `service-launch` передаёт `detail.serviceId` в режиме `event-only`. Отдельная кнопка сведений в каталоге отправляет `product-info` с `detail.product` для страницы продукта.
- Значимые элементы шаблона: `img`, `platform-icon`, `button`, `a`.

## Варианты и состояния

- `default` показывает сервисы из `includeServiceIds`.
- `catalog` использует те же ссылки и добавляет короткое описание и кнопку сведений. Отключённый сервис не открывается.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-hidden`, `aria-label`.

## Мобильные устройства

Когда контейнер каталога уже 34 rem, остаются значки, названия и индикаторы состояния. Ссылки не пересоздаются. Клавиатурный фокус и порядок сохраняются.

## Короткий пример

```js
const element = document.createElement('platform-services-launcher');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-service-shell.spec.ts
uv run pytest tests/ui/design-system/components/platform-services-launcher/playwright.spec.py -v
```
