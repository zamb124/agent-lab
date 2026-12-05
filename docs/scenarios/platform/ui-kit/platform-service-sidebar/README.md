# Боковая панель сервиса

Слева — панель разделов текущего сервиса: документы, настройки, отчёты. Всё структурировано и всегда под рукой.

**Component:** `platform-service-sidebar`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-service-sidebar--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-service-sidebar--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-service-sidebar/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-service-sidebar/playwright.spec.py -v
make ui-doc
```
