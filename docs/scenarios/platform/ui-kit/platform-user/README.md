# Блок пользователя

Ваше имя и аватар в углу экрана: нажмите — откроются профиль и выход из системы.

**Component:** `platform-user`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-user--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-user--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-user/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-user/playwright.spec.py -v
make ui-doc
```
