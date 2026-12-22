# Audio Message Player

`platform-audio-message-player` is imported from `@platform/lib/components/platform-audio-message-player.js`. Contract sources: `core/frontend/static/lib/components/platform-audio-message-player.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-media-surfaces.spec.ts`.

## Purpose

The component provides the shared platform interface for audio message player. The implementation renders a `audio` and its related child elements.

## When to use

- Use `platform-audio-message-player` for the audio message player interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-audio-message-player.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-audio-message-player` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `src`, `fileName`, `durationMs`, `waveform`, `transcriptionStatus`, `transcriptionText`, `transcriptionError`, `hideTranscription`.
- Internal render state: `_isPlaying`, `_currentTime`, `_resolvedDuration`, `_playbackError`.
- DOM events emitted by the implementation: `request-transcription`.
- Significant rendered elements: `audio`, `button`, `input`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Switching sources pauses the previous audio and ignores a late playback error.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-hidden`, `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-audio-message-player');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-media-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-audio-message-player/playwright.spec.py -v
```
