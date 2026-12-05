# Плеер голосового сообщения

Голосовые сообщения в чате можно слушать прямо на месте: кнопка воспроизведения, полоса прогресса и скорость — как в привычных мессенджерах.

**Component:** `platform-audio-message-player`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-audio-message-player--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-audio-message-player--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-audio-message-player/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-audio-message-player/playwright.spec.py -v
make ui-doc
```
