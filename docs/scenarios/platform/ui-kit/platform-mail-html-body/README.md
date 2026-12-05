# Письмо в чате

Письма из вашей почты отображаются прямо в переписке с сохранением форматирования — таблицы, ссылки и выделения читаются как в оригинале.

**Component:** `platform-mail-html-body`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-mail-html-body--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-mail-html-body--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-mail-html-body/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-mail-html-body/playwright.spec.py -v
make ui-doc
```
