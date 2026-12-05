# Настройки модели ИИ

Для настройки агентов: выбор модели, температуры и лимитов — всё в понятной форме, без ручного редактирования конфигов.

**Component:** `platform-llm-config-editor`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-llm-config-editor--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-llm-config-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-llm-config-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-llm-config-editor/playwright.spec.py -v
make ui-doc
```
