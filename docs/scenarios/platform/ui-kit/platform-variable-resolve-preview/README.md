# Предпросмотр подстановки

Прежде чем отправить, проверьте, как переменные превратятся в реальные значения — сюрпризов не будет.

**Component:** `platform-variable-resolve-preview`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-variable-resolve-preview--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-variable-resolve-preview--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-variable-resolve-preview/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-variable-resolve-preview/playwright.spec.py -v
make ui-doc
```
