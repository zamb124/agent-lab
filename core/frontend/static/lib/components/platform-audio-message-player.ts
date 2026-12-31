import { priceActionStyles } from '../styles/shared/price-action.styles.js';
import './platform-icon.js';
import './platform-price-chip.js';
import { html, css } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { buttonFeedbackStyles, surfaceActionStyles } from '../styles/shared/button.styles.js';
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

    private _playRequest = 0;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        buttonFeedbackStyles,
        surfaceActionStyles,
        css`
        ${priceActionStyles}
            :host {
                display: block;
                width: min(360px, 100%);
                max-width: 100%;
                min-width: min(220px, 100%);
                box-sizing: border-box;
                --platform-audio-bar-inactive: color-mix(in srgb, var(--text-secondary) 38%, transparent);
                --platform-audio-bar-active: var(--accent);
                --platform-audio-time: var(--text-secondary);
                --platform-audio-transcribe-border: var(--glass-border-medium);
                --platform-audio-transcribe-bg: var(--glass-tint-medium);
                --platform-audio-transcribe-fg: var(--text-primary);
                --platform-audio-transcription-text: var(--text-primary);
                --platform-audio-transcription-muted: var(--text-secondary);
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
                border-radius: var(--radius-full);
                border: none;
                cursor: pointer;
                display: flex;
                align-items: center;
                justify-content: center;
                font-size: 12px;
                flex-shrink: 0;
            }

            .wave-wrap {
                flex: 1;
                min-width: 0;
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
                border-radius: var(--radius-full);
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
                accent-color: var(--platform-audio-range-accent, var(--accent));
            }

            .price-action {
                --price-target: 28px;
                align-self: flex-start;
                color: var(--platform-audio-transcribe-fg);
                background: var(--platform-audio-transcribe-bg);
                box-shadow: inset 0 0 0 1px var(--platform-audio-transcribe-border);
            }
            .transcribe-btn {
                width: 28px;
                height: 28px;
                border-radius: var(--radius-full);
                border: none;
                background: transparent;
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
                color: var(--error);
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
    }

    override disconnectedCallback(): void {
        this._stopPlayback();
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('src')) {
            this._stopPlayback();
            this._currentTime = 0;
            this._resolvedDuration = 0;
            this._playbackError = '';
        }
    }

    private _stopPlayback(): void {
        this._playRequest++;
        this._audioEl()?.pause();
        this._isPlaying = false;
    }

    _audioEl(): HTMLAudioElement | null {
        const root = this.renderRoot;
        if (root === undefined || root === null) return null;
        const audio = root.querySelector('audio');
        return audio instanceof HTMLAudioElement ? audio : null;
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

    _handleAudioEnded(event: Event) {
        if (event.target !== this._audioEl()) return;
        this._isPlaying = false;
        this._currentTime = 0;
    }

    _onAudioError(e: Event) {
        const el = e.target;
        if (!(el instanceof HTMLAudioElement) || el !== this._audioEl() || !this.isConnected) {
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
            this._stopPlayback();
            return;
        }
        this._playbackError = '';
        const request = ++this._playRequest;
        this._isPlaying = true;
        try {
            await audio.play();
        } catch (err) {
            if (request !== this._playRequest) return;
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
                ${keyed(this.src, html`<audio
                    preload="metadata"
                    playsinline
                    src=${this.src}
                    @timeupdate=${this._handleAudioTimeUpdate}
                    @loadedmetadata=${this._handleAudioLoadedMetadata}
                    @ended=${this._handleAudioEnded}
                    @pause=${(event: Event) => {
                        if (event.target === this._audioEl() && this._audioEl()?.paused) this._isPlaying = false;
                    }}
                    @error=${this._onAudioError}
                ></audio>`)}
                ${this._playbackError
                    ? html`<div class="transcription error">${this._playbackError}</div>`
                    : ''}
                <div class="row">
                    <button class="play-btn btn primary" type="button"
                        aria-label=${this._isPlaying ? this.t('audio_player.pause') : this.t('audio_player.play')}
                        @click=${this._togglePlay}>
                        ${this._isPlaying ? 'II' : '▶'}
                    </button>
                    <div class="wave-wrap">
                        <div class="wave" aria-hidden="true">
                            ${bars.map((h, idx) => html`
                                <span class="bar ${idx < activeBarsCount ? 'active' : ''}" style=${`height:${h}px`}></span>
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
                    ${!this.hideTranscription && !transcribeDone
                        ? html`
                    <div class="price-action">
                        <button
                            type="button"
                            class="transcribe-btn surface-action"
                            title=${this.t('audio_player.transcribe_aria')}
                            aria-label=${this.t('audio_player.transcribe_aria')}
                            ?disabled=${transcribeLoading}
                            @click=${this._requestTranscription}
                        ><platform-icon name="text-fields" size="16"></platform-icon></button>
                        <platform-price-chip action="stt" compact></platform-price-chip>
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
