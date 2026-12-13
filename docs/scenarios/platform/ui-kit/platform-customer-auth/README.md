# Вход покупателя по телефону

Ваши покупатели входят в магазин по номеру телефона: ввели номер, получили код в SMS, подтвердили — и всё, без паролей.

**Component:** `platform-customer-auth`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-customer-auth--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-customer-auth--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-customer-auth/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-customer-auth/playwright.spec.py -v
make ui-doc
```
