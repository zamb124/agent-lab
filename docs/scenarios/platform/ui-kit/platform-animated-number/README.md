# Число с плавной анимацией

Числа на дашбордах и в отчётах не перескакивают резко, а плавно перетекают из одного значения в другое — глазу приятнее, а изменение заметнее.

**Component:** `platform-animated-number`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-animated-number--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-animated-number--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-animated-number/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-animated-number/playwright.spec.py -v
make ui-doc
```
