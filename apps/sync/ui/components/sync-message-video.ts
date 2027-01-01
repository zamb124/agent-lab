import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';
import '@platform/lib/components/platform-price-chip.js';
import {css, html, nothing} from 'lit';
import {PlatformElement} from '@platform/lib/platform-element/index.js';
import {formatDurationSeconds} from '@platform/lib/utils/format-duration.js';
import {formatFileSize} from '@platform/lib/utils/format-file-size.js';
import '@platform/lib/components/platform-icon.js';

/** One inline player per attachment. The parent keys it by URL. */
export class SyncMessageVideo extends PlatformElement {
    static i18nNamespace = 'sync';
    static override properties = {
        file: {attribute: false},
        src: {type: String},
        canTranscribe: {type: Boolean},
        transcribing: {type: Boolean},
        active: {type: Boolean, reflect: true},
        _duration: {state: true},
        _failed: {state: true},
    };
    declare file: Record<string, unknown>;
    declare src: string;
    declare canTranscribe: boolean;
    declare transcribing: boolean;
    declare active: boolean;
    declare _duration: number;
    declare _failed: boolean;

    static override styles = css`
        ${priceActionStyles}
        :host {
            display: grid;
            position: relative;
            isolation: isolate;
            background: var(--media-control-bg);
            color: var(--media-paper);
            font-variant-numeric: tabular-nums;
        }
        video {
            display: block;
            width: 100%;
            min-height: 128px;
            max-height: min(60svh, 480px);
            aspect-ratio: auto 16 / 9;
            object-fit: contain;
            border-radius: inherit;
        }
        :host([active]) video { background: var(--media-ink); }
        button, a {
            display: grid;
            place-items: center;
            color: inherit;
            padding: 0;
            border: 0;
            background: transparent;
            cursor: pointer;
            text-decoration: none;
        }
        button:focus-visible, a:focus-visible, video:focus-visible {
            outline: 2px solid var(--media-paper);
            outline-offset: -4px;
        }
        .play {
            position: absolute;
            inset: 0;
            border-radius: inherit;
        }
        .play platform-icon, .stamp, .tools::before {
            background: var(--media-scrim);
            border-radius: var(--radius-full);
            -webkit-backdrop-filter: blur(var(--glass-blur-medium));
            backdrop-filter: blur(var(--glass-blur-medium));
        }
        .play platform-icon {
            box-sizing: content-box;
            padding: var(--space-4);
            border: 1px solid var(--sync-call-border-strong);
            transition: background var(--motion-duration-micro);
        }
        .play:hover platform-icon, .tools :is(button, a):hover {
            background: color-mix(in srgb, var(--media-ink) 70%, transparent);
        }
        .stamp {
            position: absolute;
            inset: var(--space-2) auto auto var(--space-2);
            padding: var(--space-1) var(--space-2);
            font-size: var(--text-xs);
            font-weight: var(--font-semibold);
            line-height: 1.2;
            pointer-events: none;
        }
        .tools {
            position: absolute;
            top: 0;
            right: var(--space-2);
            display: flex;
            isolation: isolate;
            transition: opacity var(--motion-duration-micro);
        }
        .tools::before {
            content: '';
            position: absolute;
            inset: 6px 0;
            z-index: -1;
        }
        /* Native controls also occupy the top edge when paused in WebKit. */
        video[controls] ~ .tools { display: none; }
        .tools :is(button, a) {
            width: 48px;
            height: 48px;
        }
        .tools > a { border-radius: var(--radius-full); }
        .tools .price-action {
            color: inherit;
            background: transparent;
            box-shadow: none;
        }
        .tools platform-price-chip::part(badge) { color: var(--media-paper); }
        .tools button:disabled { cursor: progress; }
        @media (hover: hover) and (pointer: fine) {
            .tools { top: var(--space-2); }
            .tools::before { inset: 0; }
            .tools :is(button, a) { width: 36px; height: 36px; }
            :host(:not(:hover):not(:focus-within)) .tools:not(:has(:disabled)) {
                opacity: 0;
                pointer-events: none;
            }
        }
        .failure {
            display: grid;
            place-items: center;
            gap: var(--space-2);
            padding: var(--space-4);
            font-size: var(--text-sm);
            text-align: center;
            overflow-wrap: anywhere;
        }
        .failure a { min-height: 48px; text-decoration: underline; }
    `;

    constructor() {
        super();
        this._duration = 0;
        this._failed = false;
        this.active = false;
    }

    private _metadata(event: Event) {
        const video = event.currentTarget;
        if (video instanceof HTMLVideoElement && Number.isFinite(video.duration)) {
            this._duration = video.duration;
        }
    }

    private async _play() {
        const video = this.renderRoot.querySelector('video');
        if (!video) return;
        this.active = true;
        try {
            await video.play();
            if (this.isConnected) video.focus({preventScroll: true});
        } catch (error) {
            this.active = false;
            if (error instanceof DOMException && error.name === 'AbortError') return;
            this._failed = true;
        }
    }

    private _stamp() {
        const {duration_ms, file_size} = this.file;
        const seconds = this._duration > 0 ? this._duration
            : typeof duration_ms === 'number' ? duration_ms / 1000 : 0;
        if (seconds > 0) return formatDurationSeconds(Math.ceil(seconds));
        return typeof file_size === 'number' ? formatFileSize(file_size) : nothing;
    }

    override render() {
        const name = typeof this.file.original_name === 'string' && this.file.original_name
            ? this.file.original_name : this.t('bubble.file_fallback');
        const download = this.t('bubble.download_title');
        if (this._failed) return html`
            <div class="failure">
                <platform-icon name="videocam-off" size="24"></platform-icon>
                <span role="status">${this.t('message_bubble.video_unavailable')}</span>
                <a href=${this.src} download=${name}>${download} · ${name}</a>
            </div>`;
        const busy = this.transcribing || this.file.transcription_status === 'processing';
        const transcribe = busy ? this.t('message_bubble.transcribe_processing') : this.t('message_bubble.action_transcribe');
        const stamp = this._stamp();
        // Request a frame even where WebKit stops at metadata without a poster.
        const preview = this.src.includes('#') ? this.src : this.src + '#t=0.001';
        return html`
            <video playsinline preload="metadata" ?controls=${this.active} aria-label=${name}
                @durationchange=${this._metadata} @ended=${() => { this.active = false; }}
                @loadedmetadata=${() => {
                    const video = this.renderRoot.querySelector('video');
                    if (video) this.toggleAttribute('data-vertical', video.videoWidth < 0.72 * video.videoHeight);
                }}
                @error=${() => { this.active = false; this._failed = true; }}
                src=${preview}></video>
            ${this.active ? nothing : html`
                <button type="button" class="play" @click=${this._play} aria-label=${this.t('message_bubble.play_video') + ' ' + name}>
                    <platform-icon name="play" size="24"></platform-icon>
                </button>
                ${stamp === nothing ? nothing : html`<span class="stamp">${stamp}</span>`}
            `}
            <div class="tools">
                ${!this.canTranscribe || this.file.transcription_status === 'done' ? nothing : html`
                    <span class="price-action">
                        <button type="button" title=${transcribe} aria-label=${transcribe} ?disabled=${busy}
                            @click=${() => this.emit('request-transcription', {})}>
                            <platform-icon name=${busy ? 'hourglass-top' : 'text-fields'} size="18"></platform-icon>
                        </button>
                        <platform-price-chip action="stt" compact></platform-price-chip>
                    </span>`}
                <a href=${this.src} download=${name} title=${download} aria-label=${download + ' ' + name}>
                    <platform-icon name="download" size="18"></platform-icon>
                </a>
            </div>
        `;
    }
}

customElements.define('sync-message-video', SyncMessageVideo);
