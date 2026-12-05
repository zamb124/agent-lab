# Выбор пространства

Пространства — это папки верхнего уровня для отделов и проектов. Переключайтесь между ними в верхней части панели.

**Component:** `platform-sidebar-namespace-select`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-sidebar-namespace-select--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-sidebar-namespace-select--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-sidebar-namespace-select/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-sidebar-namespace-select/playwright.spec.py -v
make ui-doc
```
