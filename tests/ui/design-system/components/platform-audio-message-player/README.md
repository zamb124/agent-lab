# Audio Message Player

`platform-audio-message-player` импортируется из `@platform/lib/components/platform-audio-message-player.js`. Источник контракта: `core/frontend/static/lib/components/platform-audio-message-player.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-media-surfaces.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для аудио сообщения проигрывателя. Реализация строит интерфейс на `audio` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-audio-message-player` для аудио сообщения проигрывателя; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-audio-message-player.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-audio-message-player` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `src`, `fileName`, `durationMs`, `waveform`, `transcriptionStatus`, `transcriptionText`, `transcriptionError`, `hideTranscription`.
- Внутренние состояния рендера: `_isPlaying`, `_currentTime`, `_resolvedDuration`, `_playbackError`.
- DOM-события из реализации: `request-transcription`.
- Значимые элементы шаблона: `audio`, `button`, `input`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Смена источника останавливает предыдущее аудио и изолирует запоздавшую ошибку.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-hidden`, `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-audio-message-player');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-media-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-audio-message-player/playwright.spec.py -v
```
