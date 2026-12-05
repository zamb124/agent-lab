# Политика секретов

Ключи и пароли интеграций хранятся как секреты: здесь видно, кто и как может их использовать. Сами значения никогда не показываются.

**Component:** `platform-variable-secret-policy`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-variable-secret-policy--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-variable-secret-policy--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-variable-secret-policy/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-variable-secret-policy/playwright.spec.py -v
make ui-doc
```
