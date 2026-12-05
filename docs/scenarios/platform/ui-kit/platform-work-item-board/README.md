# Доска задач

Задачи на доске по колонкам-статусам — как канбан: перетаскивайте карточки, и вся команда видит прогресс.

**Component:** `platform-work-item-board`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-work-item-board--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-work-item-board--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-work-item-board/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-work-item-board/playwright.spec.py -v
make ui-doc
```
