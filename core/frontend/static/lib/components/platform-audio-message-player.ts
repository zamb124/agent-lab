import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
function formatDuration(seconds: number): string {
    if (!Number.isFinite(seconds) || seconds < 0) {
        return '00:00';
    }
    const total = Math.floor(seconds);
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export class PlatformAudioMessagePlayer extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        src: { type: String },
        fileName: { type: String, attribute: 'file-name' },
        durationMs: { type: Number, attribute: 'duration-ms' },
        waveform: { type: Array },
        transcriptionStatus: { type: String, attribute: 'transcription-status' },
        transcriptionText: { type: String, attribute: 'transcription-text' },
        transcriptionError: { type: String, attribute: 'transcription-error' },
        hideTranscription: { type: Boolean, attribute: 'hide-transcription' },
        _isPlaying: { state: true },
        _currentTime: { state: true },
        _resolvedDuration: { state: true },
        _playbackError: { state: true },
    };
    declare src: string;
    declare fileName: string;
    declare durationMs: number;
    declare waveform: number[];
    declare transcriptionStatus: string;
    declare transcriptionText: string;
    declare transcriptionError: string;
    declare hideTranscription: boolean;
    declare _isPlaying: boolean;
    declare _currentTime: number;
    declare _resolvedDuration: number;
    declare _playbackError: string;

    private _onAudioTimeUpdate: () => void;
    private _onAudioLoadedMetadata: () => void;
    private _onAudioEnded: () => void;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                width: min(360px, 100%);
                max-width: 100%;
                min-width: min(220px, 100%);
                box-sizing: border-box;
                --platform-audio-bar-inactive: rgba(8, 105, 60, 0.33);
                --platform-audio-bar-active: rgba(8, 105, 60, 0.88);
                --platform-audio-time: rgba(6, 95, 70, 0.95);
                --platform-audio-transcribe-border: rgba(6, 95, 70, 0.38);
                --platform-audio-transcribe-bg: rgba(255, 255, 255, 0.56);
                --platform-audio-transcribe-fg: rgba(6, 95, 70, 0.95);
                --platform-audio-transcription-text: rgba(6, 95, 70, 0.95);
                --platform-audio-transcription-muted: rgba(6, 95, 70, 0.62);
            }

            .root {
                width: 100%;
                min-width: 0;
                max-width: 100%;
                border: none;
                background: transparent;
                padding: 0;
                display: flex;
                flex-direction: column;
                gap: 6px;
                box-sizing: border-box;
            }

            .row {
                display: flex;
                align-items: flex-start;
                gap: 8px;
            }

            .play-btn {
                width: 32px;
                height: 32px;
                border-radius: 50%;
                border: none;
                background: #13a75d;
                color: #fff;
                cursor: pointer;
                display: flex;
                align-items: center;
                justify-content: center;
                font-size: 12px;
                flex-shrink: 0;
            }

            .play-btn:hover {
                filter: brightness(1.05);
            }

            .wave-wrap {
                flex: 1;
                min-width: min(120px, 100%);
                display: flex;
                flex-direction: column;
                gap: 3px;
            }

            .wave {
                position: relative;
                height: 16px;
                display: flex;
                align-items: flex-end;
                gap: 2px;
                flex-wrap: nowrap;
                min-width: 0;
            }

            .bar {
                width: 3px;
                flex: 0 0 3px;
                border-radius: 999px;
                background: var(--platform-audio-bar-inactive);
                min-height: 3px;
            }

            .bar.active {
                background: var(--platform-audio-bar-active);
            }

            .time {
                font-size: 12px;
                color: var(--platform-audio-time);
                white-space: nowrap;
                line-height: 1.15;
            }

            .time-row {
                display: flex;
                justify-content: flex-end;
                min-height: 14px;
            }

            input[type='range'] {
                width: 100%;
                margin: 0;
                accent-color: var(--platform-audio-range-accent, #0d7a45);
            }

            .actions {
                display: flex;
                align-items: center;
                justify-content: flex-end;
                align-self: flex-start;
                padding-top: 0;
                margin-top: 1px;
            }

            .transcribe-btn {
                width: 24px;
                height: 24px;
                border-radius: 8px;
                border: 1px solid var(--platform-audio-transcribe-border);
                background: var(--platform-audio-transcribe-bg);
                color: var(--platform-audio-transcribe-fg);
                cursor: pointer;
                font-size: 12px;
                font-weight: 700;
                line-height: 1;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: 0;
            }

            .transcribe-btn:disabled {
                opacity: 0.5;
                cursor: not-allowed;
            }

            .transcription {
                font-size: 12px;
                line-height: 1.35;
                color: var(--platform-audio-transcription-text);
                white-space: pre-line;
                word-break: break-word;
                overflow-wrap: anywhere;
                margin: 0;
                padding: 0;
                align-self: stretch;
                text-align: start;
            }

            .transcription.muted {
                color: var(--platform-audio-transcription-muted);
                font-style: italic;
            }

            .transcription.error {
                color: #b91c1c;
            }
        `,
    ];

    constructor() {
        super();
        this.src = '';
        this.fileName = '';
        this.durationMs = 0;
        this.waveform = [];
        this.transcriptionStatus = 'idle';
        this.transcriptionText = '';
        this.transcriptionError = '';
        this._isPlaying = false;
        this._currentTime = 0;
        this._resolvedDuration = 0;
        this._playbackError = '';
        this._onAudioTimeUpdate = this._handleAudioTimeUpdate.bind(this);
        this._onAudioLoadedMetadata = this._handleAudioLoadedMetadata.bind(this);
        this._onAudioEnded = this._handleAudioEnded.bind(this);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._bindAudioListeners();
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback?.();
        this._unbindAudioListeners();
    }

    override firstUpdated(changed: PropertyValues<this>): void {
        this._bindAudioListeners();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (changed.has('src')) {
            this._isPlaying = false;
            this._currentTime = 0;
            this._resolvedDuration = 0;
            this._playbackError = '';
            this._bindAudioListeners();
        }
    }

    _audioEl(): HTMLAudioElement | null {
        const root = this.renderRoot;
        if (root === undefined || root === null) return null;
        const audio = root.querySelector('audio');
        return audio instanceof HTMLAudioElement ? audio : null;
    }

    _bindAudioListeners() {
        this._unbindAudioListeners();
        const audio = this._audioEl();
        if (!audio) {
            return;
        }
        audio.addEventListener('timeupdate', this._onAudioTimeUpdate);
        audio.addEventListener('loadedmetadata', this._onAudioLoadedMetadata);
        audio.addEventListener('ended', this._onAudioEnded);
    }

    _unbindAudioListeners() {
        const audio = this._audioEl();
        if (!audio) {
            return;
        }
        audio.removeEventListener('timeupdate', this._onAudioTimeUpdate);
        audio.removeEventListener('loadedmetadata', this._onAudioLoadedMetadata);
        audio.removeEventListener('ended', this._onAudioEnded);
    }

    _handleAudioTimeUpdate() {
        const audio = this._audioEl();
        if (!audio) {
            return;
        }
        this._currentTime = audio.currentTime;
    }

    _handleAudioLoadedMetadata() {
        const audio = this._audioEl();
        if (!audio) {
            return;
        }
        if (Number.isFinite(audio.duration) && audio.duration > 0) {
            this._resolvedDuration = audio.duration;
        }
    }

    _handleAudioEnded() {
        this._isPlaying = false;
        this._currentTime = 0;
    }

    _onAudioError(e: Event) {
        const el = e.target;
        if (!(el instanceof HTMLAudioElement)) {
            return;
        }
        const me = el.error;
        this._isPlaying = false;
        let msg = 'Не удалось воспроизвести аудио.';
        if (me) {
            if (me.code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED) {
                msg =
                    'Формат не поддерживается в Safari на iPhone (часто старые WebM). '
                    + 'Новые голосовые перекодируются на сервере в M4A.';
            } else if (me.code === MediaError.MEDIA_ERR_NETWORK) {
                msg = 'Не удалось загрузить аудио (сеть).';
            } else if (me.code === MediaError.MEDIA_ERR_DECODE) {
                msg = 'Не удалось декодировать аудио.';
            }
        }
        this._playbackError = msg;
    }

    _effectiveDuration() {
        if (this._resolvedDuration > 0) {
            return this._resolvedDuration;
        }
        if (Number.isFinite(this.durationMs) && this.durationMs > 0) {
            return this.durationMs / 1000;
        }
        return 0;
    }

    async _togglePlay() {
        const audio = this._audioEl();
        if (!audio) {
            throw new Error('Audio element not found.');
        }
        if (this._isPlaying) {
            audio.pause();
            this._isPlaying = false;
            return;
        }
        this._playbackError = '';
        try {
            await audio.play();
            this._isPlaying = true;
        } catch (err) {
            this._isPlaying = false;
            const name = err && typeof err === 'object' && 'name' in err ? err.name : '';
            const text =
                name === 'NotSupportedError'
                    ? 'Воспроизведение этого формата недоступно в браузере.'
                    : (err instanceof Error ? err.message : String(err));
            this._playbackError = text;
            this.dispatch('ui/toast/show', { type: 'warning', message: text, duration: 5000 });
        }
    }

    _seek(e: Event): void {
        const audio = this._audioEl();
        if (!audio) {
            throw new Error('Audio element not found.');
        }
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
            throw new Error('platform-audio-message-player: seek target must be an input');
        }
        const value = Number(target.value);
        if (!Number.isFinite(value) || value < 0) {
            return;
        }
        audio.currentTime = value;
        this._currentTime = value;
    }

    _requestTranscription() {
        this.dispatchEvent(new CustomEvent('request-transcription', {
            bubbles: true,
            composed: true,
        }));
    }

    _transcriptionForDisplay() {
        const raw = this.transcriptionText;
        if (typeof raw !== 'string') {
            return '';
        }
        return raw.trimEnd();
    }

    _hasTranscriptionToShow() {
        return this._transcriptionForDisplay() !== '';
    }

    _renderTranscriptionBlock() {
        if (this.transcriptionStatus === 'processing') {
            return html`<div class="transcription">${this.t('audio_player.transcribe_processing')}</div>`;
        }
        if (this.transcriptionStatus === 'failed') {
            return html`<div class="transcription error">${this.t('audio_player.transcribe_failed')}</div>`;
        }
        if (this.hideTranscription) {
            return '';
        }
        if (this.transcriptionStatus === 'done') {
            if (this._hasTranscriptionToShow()) {
                return html`<div class="transcription">${this._transcriptionForDisplay()}</div>`;
            }
            return html`<div class="transcription muted">${this.t('audio_player.no_speech')}</div>`;
        }
        return '';
    }

    _bars() {
        if (Array.isArray(this.waveform) && this.waveform.length > 0) {
            return this.waveform.slice(0, 48).map((v) => {
                if (typeof v !== 'number' || !Number.isFinite(v)) {
                    return 5;
                }
                return Math.max(3, Math.min(16, Math.round(v)));
            });
        }
        return [4, 7, 10, 12, 8, 6, 9, 11, 8, 5, 7, 10, 12, 9, 6, 8, 10, 6, 5, 8, 11, 9, 7, 5];
    }

    override render(): TemplateResult {
        if (typeof this.src !== 'string' || this.src === '') {
            throw new Error('src обязателен для audio player.');
        }
        const duration = this._effectiveDuration();
        const limit = duration > 0 ? duration : 0;
        const current = Math.min(this._currentTime, limit);
        const bars = this._bars();
        const activeRatio = duration > 0 ? current / duration : 0;
        const activeBarsCount = Math.floor(activeRatio * bars.length);
        const transcribeLoading = this.transcriptionStatus === 'processing';
        const transcribeDone = this.transcriptionStatus === 'done';

        return html`
            <div class="root">
                <audio
                    preload="metadata"
                    playsinline
                    src=${this.src}
                    @error=${this._onAudioError}
                ></audio>
                ${this._playbackError
                    ? html`<div class="transcription error">${this._playbackError}</div>`
                    : ''}
                <div class="row">
                    <button class="play-btn" type="button"
                        aria-label=${this._isPlaying ? this.t('audio_player.pause') : this.t('audio_player.play')}
                        @click=${this._togglePlay}>
                        ${this._isPlaying ? 'II' : '▶'}
                    </button>
                    <div class="wave-wrap">
                        <div class="wave" aria-hidden="true">
                            ${bars.map((h, idx) => html`
                                <span class="bar ${idx <= activeBarsCount ? 'active' : ''}" style=${`height:${h}px`}></span>
                            `)}
                        </div>
                        <input
                            type="range"
                            aria-label=${this.t('audio_player.seek')}
                            aria-valuetext=${formatDuration(current)}
                            min="0"
                            max=${duration > 0 ? duration : 0}
                            step="0.01"
                            .value=${current}
                            @input=${this._seek}
                        />
                        <div class="time-row">
                            <span class="time">${formatDuration(current)} / ${formatDuration(Math.ceil(duration))}</span>
                        </div>
                    </div>
                    ${!transcribeDone
                        ? html`
                    <div class="actions">
                        <button
                            type="button"
                            class="transcribe-btn"
                            title=${this.t('audio_player.transcribe_aria')}
                            aria-label=${this.t('audio_player.transcribe_aria')}
                            ?disabled=${transcribeLoading}
                            @click=${this._requestTranscription}
                        >A</button>
                    </div>
                `
                        : ''}
                </div>
                ${this._renderTranscriptionBlock()}
            </div>
        `;
    }
}

customElements.define('platform-audio-message-player', PlatformAudioMessagePlayer);
