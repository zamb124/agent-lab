# Голосовой ввод

Нажмите микрофон и говорите — платформа превратит речь в текст. Удобно для длинных сообщений и заметок на ходу.

**Component:** `platform-voice-dictation`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-voice-dictation--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-voice-dictation--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-voice-dictation/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-voice-dictation/playwright.spec.py -v
make ui-doc
```
