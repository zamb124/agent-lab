# Карточка пользователя

Нажмите на коллегу — откроется его карточка: имя, роль, контакты, чем занимается.

**Component:** `platform-user-info-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-user-info-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-user-info-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-user-info-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-user-info-modal/playwright.spec.py -v
make ui-doc
```
