# Действия с ответом ассистента

Под каждым ответом ассистента есть кнопки: озвучить текст голосом, скопировать или попросить исправить. Наведите на ответ — и они появятся.

**Component:** `platform-assistant-message-actions`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-assistant-message-actions--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-assistant-message-actions--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-assistant-message-actions/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-assistant-message-actions/playwright.spec.py -v
make ui-doc
```
