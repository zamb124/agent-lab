# Командная строка (Ctrl+K)

Нажмите Ctrl+K — и начните печатать, что ищете: документ, клиента или действие. Платформа найдёт и сразу откроет. Самый быстрый способ навигации.

**Component:** `platform-command-palette`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-command-palette--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-command-palette--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-command-palette/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-command-palette/playwright.spec.py -v
make ui-doc
```
