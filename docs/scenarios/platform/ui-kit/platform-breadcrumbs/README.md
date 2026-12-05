# Хлебные крошки

Цепочка вверху страницы показывает, где вы находитесь: «Документы → Договоры → Договор № 15». Нажмите на любой элемент — и вернётесь туда мгновенно.

**Component:** `platform-breadcrumbs`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-breadcrumbs--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-breadcrumbs--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-breadcrumbs/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-breadcrumbs/playwright.spec.py -v
make ui-doc
```
