# Прикреплённые файлы

Файлы, приложенные к задаче или документу, видны аккуратными карточками: имя, размер, одно нажатие — и файл открыт.

**Component:** `platform-file-attachments`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-file-attachments--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-file-attachments--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-file-attachments/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-file-attachments/playwright.spec.py -v
make ui-doc
```
