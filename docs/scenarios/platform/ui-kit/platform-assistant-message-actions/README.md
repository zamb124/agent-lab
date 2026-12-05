# Действия с ответом ассистента

Под каждым ответом ассистента есть кнопки: озвучить текст голосом, скопировать или попросить исправить. Наведите на ответ — и они появятся.

**Component:** `platform-assistant-message-actions`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-assistant-message-actions--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-assistant-message-actions--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-assistant-message-actions/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-assistant-message-actions/playwright.spec.py -v
make ui-doc
```
