# Переключатель «да/нет»

Простые настройки «включено/выключено» переключаются одним движением — понятный тумблер вместо галочек.

**Component:** `platform-field-boolean`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-field-boolean--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-field-boolean--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field-boolean/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field-boolean/playwright.spec.py -v
make ui-doc
```
