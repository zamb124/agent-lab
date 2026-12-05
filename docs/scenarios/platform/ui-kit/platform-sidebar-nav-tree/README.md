# Дерево разделов

Вложенные разделы показаны деревом: раскрывайте ветки и быстро находите нужное место.

**Component:** `platform-sidebar-nav-tree`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-sidebar-nav-tree--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-sidebar-nav-tree--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-sidebar-nav-tree/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-sidebar-nav-tree/playwright.spec.py -v
make ui-doc
```
