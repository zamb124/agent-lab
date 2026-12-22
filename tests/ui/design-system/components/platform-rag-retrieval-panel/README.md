# Rag Retrieval Panel

`platform-rag-retrieval-panel` импортируется из `@platform/lib/components/rag/platform-rag-retrieval-panel.js`. Источник контракта: `core/frontend/static/lib/components/rag/platform-rag-retrieval-panel.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-parameter-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для RAG поисковой выдачи панели. Реализация строит интерфейс на `platform-field` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-rag-retrieval-panel` для RAG поисковой выдачи панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/rag/platform-rag-retrieval-panel.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-rag-retrieval-panel` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `platformDefaults`, `disabled`, `showPlatformDefaultsToggle`, `compact`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `platform-field`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- При наследовании настроек ручные поля заблокированы. Возврат к своим параметрам сохраняет значения.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-rag-retrieval-panel');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-parameter-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-rag-retrieval-panel/playwright.spec.py -v
```
