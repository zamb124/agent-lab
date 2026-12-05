# Запуск сервисов

Плитка всех сервисов платформы с узнаваемыми иконками — как экран приложений на телефоне.

**Component:** `platform-services-launcher`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-services-launcher--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-services-launcher--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-services-launcher/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-services-launcher/playwright.spec.py -v
make ui-doc
```
