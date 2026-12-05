# Колокольчик уведомлений

Все важные события — новые задачи, ответы клиентов, завершение автоматики — собираются у колокольчика. Цифра показывает, сколько непрочитанных.

**Component:** `platform-notification-manager`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-notification-manager--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-notification-manager--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-notification-manager/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-notification-manager/playwright.spec.py -v
make ui-doc
```
