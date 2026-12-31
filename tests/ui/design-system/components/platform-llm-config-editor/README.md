# Llm Config Editor

`platform-llm-config-editor` импортируется из `@platform/lib/components/llm/llm-config-editor.js`. Источник контракта: `core/frontend/static/lib/components/llm/llm-config-editor.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для LLM конфигурации редактора. Реализация строит интерфейс на `platform-llm-config-editor` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-llm-config-editor` для LLM конфигурации редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/llm/llm-config-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-llm-config-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `config`, `capability`, `providerCatalog`, `platformModel`, `costOrigin`, `providerFixed`, `clearable`, `readOnly`.
- Слот `connection` позволяет настройкам компании добавить выбор сохранённого ключа.
- DOM-события из реализации: `change`, `clear-override`.
- Значимые элементы шаблона: `platform-llm-config-editor`, `platform-field`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Выбор основной и резервной модели использует каталог провайдеров, включая пустую выдачу.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-llm-config-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/ui/design-system/components/platform-llm-config-editor/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-llm-config-editor/playwright.spec.py -v
```
