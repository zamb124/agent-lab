# Вход покупателя по телефону

Ваши покупатели входят в магазин по номеру телефона: ввели номер, получили код в SMS, подтвердили — и всё, без паролей.

**Component:** `platform-customer-auth`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-customer-auth--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-customer-auth--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-customer-auth/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-customer-auth/playwright.spec.py -v
make ui-doc
```
