# Голосовой ввод

Нажмите микрофон и говорите — платформа превратит речь в текст. Удобно для длинных сообщений и заметок на ходу.

**Component:** `platform-voice-dictation`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-voice-dictation--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-voice-dictation--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-voice-dictation/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-voice-dictation/playwright.spec.py -v
make ui-doc
```
