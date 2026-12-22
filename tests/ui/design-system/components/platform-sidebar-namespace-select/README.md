# Переключатель пространства

## Назначение

`platform-sidebar-namespace-select` показывает, с данными какого пространства компании работает человек. Нажмите название, чтобы увидеть доступные варианты. Галочка отмечает текущее пространство.

## Когда использовать

В шапках NetWorkle, Office и Wiki. Импортируйте `@platform/lib/components/layout/platform-sidebar-namespace-select.js`. Сервис передаёт список из собственной коллекции и сохраняет выбранное имя через `setPlatformNamespaceSelection`.

## Когда не использовать

Для выбора папки, фильтра одной таблицы и редактирования названия есть отдельные элементы. Личные и технические пространства в списке компании недоступны.

## Публичный контракт

- `companyId` задаёт компанию. При её смене поиск очищается. `label` даёт кнопке доступное имя. `value` содержит выбранное имя из `options`. Каждый пункт содержит `name` для API и `title` для отображения. Поиск учитывает оба поля. При совпадении заголовков под ними видно имя.
- `allLabel` разрешает пустое значение в NetWorkle. `editTitle` и `addTitle` включают независимые команды `edit-request` и `add-request`.
- `change` передаёт `detail.value` при явном выборе другого пункта. Заголовок меняется после обновления `value` сервисом. `dismiss-request` закрывает нижнюю панель при повторном выборе. `retry-request` запрашивает повторную загрузку.

## Варианты и состояния

Вариант `default` из `manifest.yaml` показывает три пространства. `disabled` блокирует открытие. `loading` показывает загрузку, `failed` предлагает повторить. Различайте пустой список и отсутствие совпадений.

## Клавиатура и доступность

Enter, пробел или стрелка открывают список. В поиске Enter выбирает первое совпадение непустого запроса. Стрелки переводят фокус на пункты, Home и End перемещают к краям. Escape закрывает окно и возвращает фокус. Уход фокуса не меняет выбор.

## Мобильные устройства

На сенсорном экране список открывается без клавиатуры. `WorkspacePickerSheet` передаёт `inline`, чтобы встроить поиск и список прямо в нижнюю панель.

## Короткий пример

```js
const picker = document.createElement('platform-sidebar-namespace-select');
picker.label = 'Workspace';
picker.companyId = 'team';
picker.options = [{ name: 'native_ui', title: 'НАТИВНОСТЬ UI' }, { name: 'design', title: 'Design' }];
picker.value = 'native_ui';
picker.addEventListener('change', event => selectWorkspace(event.detail.value));
container.append(picker);
```

## Визуальная демонстрация

`playwright.spec.py` показывает закрытый заголовок и список с поиском и двумя командами. `tests/frontend_core/browser/components/namespace-select-tracking.spec.ts` проверяет поведение, ширину, высоту кнопок и размеры контуров иконок.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/namespace-select-tracking.spec.ts
make test-up
uv run pytest tests/ui/design-system/components/platform-sidebar-namespace-select/playwright.spec.py -v
```
