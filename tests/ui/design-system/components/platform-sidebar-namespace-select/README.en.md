# Workspace switcher

## Purpose

`platform-sidebar-namespace-select` shows the active company workspace. Click its title to see the available workspaces. A check marks the current one.

## When to use

Use in the NetWorkle, Office and Wiki headers. Import `@platform/lib/components/layout/platform-sidebar-namespace-select.js`. Each service supplies its own collection and commits the chosen name through `setPlatformNamespaceSelection`.

## When not to use

Use dedicated controls for folders, table filters and renaming. Personal and technical namespaces are outside the company picker.

## Public contract

- `companyId` scopes the choices. Changing it clears search. `label` supplies an accessible name. `value` is the active name in `options`. Each entry has an API `name` and a display `title`. Search matches both. Duplicate titles show their names underneath.
- `allLabel` enables an empty value in NetWorkle. `editTitle` and `addTitle` expose the separate `edit-request` and `add-request` commands.
- `change` carries `detail.value` on explicit selection of a different entry. The header reflects the value supplied by the service. Selecting the current entry inline emits `dismiss-request`. Reload on `retry-request`.

## Variants and states

The `default` variant in `manifest.yaml` has three workspaces. `disabled` prevents opening, `loading` shows progress, and `failed` offers a retry. Empty lists and empty search results have separate messages.

## Keyboard and accessibility

Enter, Space or an arrow key opens the list. In search, Enter chooses the first match for a nonempty query. Arrow keys move to the items. Home and End jump to the ends. Escape closes and restores focus. Blur leaves the selection unchanged.

## Mobile

Touch users can pick immediately without opening the keyboard. `WorkspacePickerSheet` uses `inline` to embed search and results directly in the bottom sheet.

## Short example

```js
const picker = document.createElement('platform-sidebar-namespace-select');
picker.label = 'Workspace';
picker.companyId = 'team';
picker.options = [{ name: 'native_ui', title: 'НАТИВНОСТЬ UI' }, { name: 'design', title: 'Design' }];
picker.value = 'native_ui';
picker.addEventListener('change', event => selectWorkspace(event.detail.value));
container.append(picker);
```

## Visual demonstration

`playwright.spec.py` shows the title and the open panel with search and two actions. `tests/frontend_core/browser/components/namespace-select-tracking.spec.ts` checks behavior, button geometry and the dimensions of the actual icon paths.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/namespace-select-tracking.spec.ts
make test-up
uv run pytest tests/ui/design-system/components/platform-sidebar-namespace-select/playwright.spec.py -v
```
