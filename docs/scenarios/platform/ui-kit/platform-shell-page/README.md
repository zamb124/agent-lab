# Страница платформы

Каркас любой страницы: шапка, боковая панель, содержимое. Если адрес не найден, вы увидите понятную страницу 404 с кнопкой домой.

**Component:** `platform-shell-page`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-shell-page--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-shell-page--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-shell-page/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-shell-page/playwright.spec.py -v
make ui-doc
```
