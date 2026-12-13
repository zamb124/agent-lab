# Пустое состояние

`platform-empty-state` импортируется из `@platform/lib/components/platform-empty-state.js`. Источник контракта: `core/frontend/static/lib/components/platform-empty-state.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Показывает состояние списка при загрузке, отсутствии данных или ошибке запроса.

## Когда использовать

В узкой панели включите `compact`. Дайте короткий заголовок на языке пользователя и подскажите следующий шаг.

## Когда не использовать

При обновлении оставьте уже загруженные результаты на экране. Для действия в процессе используйте состояние загрузки самой кнопки.

## Публичный контракт

`title` сообщает состояние, `hint` поясняет его, `icon` служит для оформления. В основной слот поместите действия. Собственных событий нет.

## Варианты и состояния

- `default` показывает значок, заголовок, подсказку и доступные действия.
- `compact` уменьшает отступы и размер значка.
- `loading` заменяет значок каркасом из трёх строк и скрывает действия до ответа.

## Клавиатура и доступность

Заголовок получает `role="status"`. Декоративные строки скрыты от экранного диктора. Фокус и клавиатура работают через элементы в слоте.

## Мобильные устройства

Для узких списков подходит компактный вариант. Анимации учитывают настройку ограничения движения.

## Короткий пример

```js
const element = document.createElement('platform-empty-state');
element.icon = 'inbox';
element.title = 'Здесь пока ничего нет';
element.hint = 'Создайте первый документ, и он появится в этом списке';
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-empty-state/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-empty-state/playwright.spec.py -v
```
