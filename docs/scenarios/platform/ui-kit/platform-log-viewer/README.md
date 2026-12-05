# Просмотр журнала

Технический журнал работы системы: если что-то пошло не так, здесь поддержка найдёт подробности.

**Component:** `platform-log-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-log-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-log-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-log-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-log-viewer/playwright.spec.py -v
make ui-doc
```
