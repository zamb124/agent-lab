# Просмотр журнала

Технический журнал работы системы: если что-то пошло не так, здесь поддержка найдёт подробности.

**Component:** `platform-log-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-log-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-log-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-log-viewer/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-log-viewer/playwright.spec.py -v
make ui-doc
```
