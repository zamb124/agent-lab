/**
 * ``<flow-ui-hitl-composer>`` — композер оператора HITL, когда у интерфейса нет блока
 * conversation: textarea + выбор файлов + отправка. Состояние черновика внутри компонента,
 * наружу — событие ``hitl-composer-send`` с ``{text, files}``.
 */

import { LitElement, html, css } from 'lit';
import { formControlValue } from './platform-flow-ui-helpers.js';
import { flowUIText, hitlComposerSendLabel } from '../utils/text.js';
import type { HitlMode } from './platform-flow-ui-helpers.js';

export class FlowUIHitlComposer extends LitElement {
    declare locale: string;
    declare hitlMode: HitlMode | null;
    private declare _text: string;
    private declare _files: File[];

    static override properties = {
        locale: { type: String },
        hitlMode: { type: String, attribute: 'hitl-mode' },
        _text: { state: true },
        _files: { state: true },
    };

    static override styles = css`
        :host {
            flex: 0 0 auto;
            width: min(100% - 24px, var(--flow-ui-feed-width));
            box-sizing: border-box;
            display: grid;
            gap: 8px;
            margin: 8px auto 12px;
            padding: 10px 12px 10px 14px;
            border-radius: var(--flow-ui-radius-2xl);
            border: 1px solid var(--flow-ui-border);
            background: var(--flow-ui-composer-bg);
            box-shadow: var(--flow-ui-composer-shadow);
            transition: var(--flow-ui-transition);
        }
        :host(:focus-within) { border-color: color-mix(in srgb, var(--flow-ui-accent) 55%, var(--flow-ui-border)); box-shadow: var(--flow-ui-composer-shadow), var(--flow-ui-focus-ring); }
        textarea {
            width: 100%;
            min-height: 44px;
            resize: none;
            box-sizing: border-box;
            border: 0;
            background: transparent;
            color: var(--flow-ui-text);
            padding: 6px 0;
            font: inherit;
            line-height: 1.5;
            outline: none;
        }
        textarea::placeholder { color: var(--flow-ui-muted); }
        .hitl-host-composer-row {
            display: flex;
            align-items: center;
            justify-content: flex-end;
            gap: 8px;
        }
        .hitl-host-composer-row input[type='file'] { flex: 1 1 auto; min-width: 0; font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-muted); }
        .hitl-host-send {
            min-height: 34px;
            padding: 0 16px;
            border: 0;
            border-radius: var(--flow-ui-radius-full);
            background: var(--flow-ui-accent);
            color: var(--flow-ui-on-accent, #fff);
            font: inherit;
            font-size: var(--flow-ui-font-size-sm);
            font-weight: 600;
            cursor: pointer;
            transition: var(--flow-ui-transition);
        }
        .hitl-host-send:not(:disabled):hover { background: var(--flow-ui-accent-hover); }
        .hitl-host-send:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
        .hitl-host-send:disabled { opacity: .45; cursor: not-allowed; }
    `;

    constructor() {
        super();
        this.locale = 'ru';
        this.hitlMode = null;
        this._text = '';
        this._files = [];
    }

    private _send() {
        const detail = { text: this._text, files: this._files };
        this._text = '';
        this._files = [];
        this.dispatchEvent(new CustomEvent('hitl-composer-send', { bubbles: true, composed: true, detail }));
    }

    override render() {
        const sendLabel = hitlComposerSendLabel(this.locale, this.hitlMode);
        const canSend = this._text.trim() !== '' || this._files.length > 0;
        return html`
            <textarea data-canon="composer" .value=${this._text} placeholder=${flowUIText(this.locale, 'composer_placeholder')}
                @input=${(event: Event) => { this._text = formControlValue(event); }}></textarea>
            <div class="hitl-host-composer-row">
                <input type="file" multiple @change=${(event: Event) => {
                    const input = event.target;
                    if (!(input instanceof HTMLInputElement)) {
                        throw new Error('flow-ui-hitl-composer: file input required');
                    }
                    const picked = input.files;
                    this._files = [...this._files, ...(picked === null ? [] : Array.from(picked))];
                    input.value = '';
                }}>
                <button type="button" class="hitl-host-send" ?disabled=${!canSend} aria-label=${sendLabel}
                    @click=${() => this._send()}>${sendLabel}</button>
            </div>
        `;
    }
}

if (!customElements.get('flow-ui-hitl-composer')) {
    customElements.define('flow-ui-hitl-composer', FlowUIHitlComposer);
}
