/**
 * TagInput — редактор тегов с поддержкой Enter, запятой и Backspace.
 */
import { fieldFeedback, type FieldFeedback } from '../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import './platform-icon.js';
import { PlatformElement } from '../platform-element/index.js';

function inputElement(event: Event): HTMLInputElement {
    const target = event.composedPath()[0];
    if (!(target instanceof HTMLInputElement)) {
        throw new Error('tag-input: event target must be an input');
    }
    return target;
}

/** Один вид тега для свободного ввода и списка допустимых значений. */
export const tagStyles = css`
    .tag-container {
        display: flex;
        flex-wrap: wrap;
        --_tag-gap: var(--space-1);
        gap: var(--_tag-gap);
        align-items: center;
        /* Share the row height with other fields while preserving the removal target. */
        padding-block: clamp(0px, (var(--field-pill-number-spin-height) - var(--control-height-dense)) / 2, var(--space-1));
        min-height: var(--field-pill-number-spin-height);
        box-sizing: border-box;
    }
    .tag {
        --_tag-inset: 2px;
        display: inline-flex;
        position: relative;
        isolation: isolate;
        align-items: center;
        min-inline-size: 0;
        max-inline-size: 100%;
        box-sizing: border-box;
        padding-inline-start: var(--space-3);
        color: var(--text-primary);
        font-size: var(--text-sm);
        font-weight: var(--font-medium);
        line-height: 1.35;
    }
    /* Keep the entire hit target in flow, with air around the visible surface. */
    .tag::before {
        content: '';
        position: absolute;
        z-index: -1;
        inset: var(--_tag-inset) 0;
        background: var(--accent-subtle);
        border: 1px solid color-mix(in srgb, var(--accent) 22%, transparent);
        border-radius: var(--radius-full);
        box-shadow: var(--platform-btn-edge);
    }
    .tag-label {
        min-inline-size: 0;
        overflow-wrap: anywhere;
        padding-block: calc(var(--_tag-inset) + var(--space-1));
    }
    .tag-label:only-child { padding-inline-end: var(--space-3); }
    .tag-remove {
        border-radius: var(--radius-full);
        display: grid;
        place-items: center;
        flex: none;
        inline-size: var(--control-height-dense);
        block-size: var(--control-height-dense);
        padding: 0;
        color: var(--accent);
        background: transparent;
        border: none;
        cursor: pointer;
        -webkit-tap-highlight-color: transparent;
    }
    .tag-remove platform-icon {
        display: grid;
        place-items: center;
        inline-size: 1.25rem;
        block-size: 1.25rem;
        background: color-mix(in srgb, currentColor 12%, transparent);
        border-radius: var(--radius-full);
        transition: var(--motion-transition-colors);
    }
    .tag-remove:disabled { cursor: not-allowed; opacity: var(--opacity-disabled); }
    .tag-remove:focus-visible { outline: none; }
    .tag-remove:focus-visible platform-icon { outline: var(--focus-outline); }
    @media (hover: hover) and (pointer: fine) {
        .tag-remove:enabled:hover platform-icon { color: var(--error); background: var(--error-bg); }
    }
    .tag-remove:enabled:active platform-icon {
        color: var(--error);
        background: var(--error-bg);
        box-shadow: var(--platform-btn-edge-pressed);
        transition: none;
    }
    @media (pointer: coarse), (hover: none) {
        .tag-container:has(.tag-remove) {
            --_tag-gap: var(--space-2);
            padding-block: 0;
            row-gap: 0;
        }
        .tag:has(.tag-remove) { --_tag-inset: calc(var(--space-3) / 2); }
        .tag-remove { inline-size: var(--control-min-tap-target); block-size: var(--control-min-tap-target); }
    }
    @media (forced-colors: active) {
        .tag::before { border-color: CanvasText; }
        .tag-remove:enabled:active platform-icon { outline: 2px solid Highlight; }
    }
`;

export function renderTag(tag: string, removeLabel = '', disabled = false, remove?: () => void): TemplateResult {
    return html`<span class="tag">
        <span class="tag-label">${tag}</span>
        ${remove ? html`<button type="button" class="tag-remove" ?disabled=${disabled}
            aria-label=${`${removeLabel} ${tag}`}
            @click=${(event: MouseEvent) => { event.stopPropagation(); remove(); }}>
            <platform-icon name="x" size="14" aria-hidden="true"></platform-icon>
        </button>` : ''}
    </span>`;
}

export class TagInput extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        tagStyles,
        css`
            :host {
                display: block;
                min-width: 0;
                width: 100%;
            }

            .tag-container { cursor: text; }
            :host([disabled]) .tag-container { cursor: not-allowed; }

            .tag-input {
                flex: 1 1 4em;
                min-width: min(4em, 100%);
                max-width: 100%;
                padding: 2px 0;
                font-size: var(--field-pill-input-size);
                font-weight: var(--field-pill-input-weight);
                color: var(--field-pill-input-color);
                background: transparent;
                border: none;
                outline: none;
            }

            /* A trailing empty editor should not create a whole new row. */
            .tag + .tag-input:placeholder-shown:not(:focus) {
                flex-basis: 0;
                min-width: 0;
                width: 0;
                margin-inline-start: calc(-1 * var(--_tag-gap));
            }

            .tag-input::placeholder {
                color: var(--field-pill-muted-color);
                font-weight: var(--font-normal);
            }
        `,
    ];

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        tags: { type: Array },
        placeholder: { type: String },
        disabled: { type: Boolean, reflect: true },
        readonly: { type: Boolean },
        /** Если true — только trim без toLowerCase (контракт platform-field-array `config.preserve_case`). По умолчанию lower-case как в NETWORKLE. */
        preserveCase: { type: Boolean, attribute: 'preserve-case' },
    };

    declare tags: string[];
    declare placeholder: string;
    declare disabled: boolean;
    declare readonly: boolean;
    declare preserveCase: boolean;

    constructor() {
        super();
        this.tags = [];
        this.placeholder = '';
        this.disabled = false;
        this.readonly = false;
        this.preserveCase = false;
    }

    _getTags(): string[] {
        return Array.isArray(this.tags) ? this.tags : [];
    }

    getTags(): string[] {
        return [...this._getTags()];
    }

    setTags(tags: string[]): void {
        this.tags = Array.isArray(tags) ? [...tags] : [];
    }

    _normalizeIncomingTag(tag: unknown): string {
        const trimmed = typeof tag === 'string' ? tag.trim() : '';
        if (this.preserveCase) {
            return trimmed;
        }
        return trimmed.toLowerCase();
    }

    _addTag(tag: string): void {
        const trimmed = this._normalizeIncomingTag(tag);
        const currentTags = this._getTags();
        if (trimmed && !currentTags.includes(trimmed)) {
            this.tags = [...currentTags, trimmed];
            this.emit('change', { tags: this.tags });
        }
    }

    _removeTag(index: number): void {
        const currentTags = this._getTags();
        this.tags = currentTags.filter((_, i) => i !== index);
        this.emit('change', { tags: this.tags });
    }

    _onKeyDown(e: KeyboardEvent): void {
        if (this.disabled || this.readonly || e.isComposing) return;
        if (e.key === 'Enter' || e.key === ',') {
            e.preventDefault();
            const input = inputElement(e);
            if (input.value.trim()) {
                this._addTag(input.value);
                input.value = '';
            }
        } else if (e.key === 'Backspace' && !inputElement(e).value) {
            const tags = this._getTags();
            if (tags.length > 0) {
                this._removeTag(tags.length - 1);
            }
        }
    }

    _onBlur(e: FocusEvent): void {
        if (this.disabled || this.readonly) return;
        const input = inputElement(e);
        if (input.value.trim()) {
            this._addTag(input.value);
            input.value = '';
        }
    }

    _focusInput(): void {
        const input = this.shadowRoot?.querySelector<HTMLInputElement>('.tag-input');
        if (input) input.focus();
    }

    override render(): TemplateResult {
        const tags = this._getTags();
        return html`
            <div class="tag-container" @click=${this._focusInput}>
                ${tags.map((tag, i) => renderTag(tag, this.t('platform_field.array_remove_value', {}, 'platform'),
                    this.disabled, this.readonly ? undefined : () => { this._removeTag(i); this._focusInput(); }))}
                ${!this.readonly ? html`
                    <input
                        type="text"
                        class="tag-input"
                        ?disabled=${this.disabled}
                        aria-label=${this.ariaLabel || this.placeholder || this.t('platform_field.array_placeholder', {}, 'platform')}
                        ${fieldFeedback(this.fieldFeedback)}
                        data-canon="tag-input"
                        placeholder=${tags.length === 0 ? this.placeholder : ' '}
                        @keydown=${this._onKeyDown}
                        @blur=${this._onBlur}
                    />
                ` : ''}
            </div>
        `;
    }
}

customElements.define('tag-input', TagInput);
