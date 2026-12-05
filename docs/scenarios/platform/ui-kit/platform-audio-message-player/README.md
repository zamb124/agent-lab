# Плеер голосового сообщения

Голосовые сообщения в чате можно слушать прямо на месте: кнопка воспроизведения, полоса прогресса и скорость — как в привычных мессенджерах.

**Component:** `platform-audio-message-player`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-audio-message-player--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-audio-message-player--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-audio-message-player/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-audio-message-player/playwright.spec.py -v
make ui-doc
```
