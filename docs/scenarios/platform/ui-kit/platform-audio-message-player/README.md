# Плеер голосового сообщения

Голосовые сообщения в чате можно слушать прямо на месте: кнопка воспроизведения, полоса прогресса и расшифровка — как в привычных мессенджерах.

**Component:** `platform-audio-message-player`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-audio-message-player--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-audio-message-player--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-audio-message-player/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-audio-message-player/playwright.spec.py -v
make ui-doc
```
