/** Shared authoring form. Only a signed-in company surface supplies the create operation. */
import { css, html, nothing } from 'lit';
import type { AssistantCreateRequest } from '../events/wire/flows.gen.js';
import { flowUIGlyph } from '../flow-ui/utils/glyph.js';
import { flowUIText, resolveFlowUILocale } from '../flow-ui/utils/text.js';
import { PlatformElement } from '../platform-element/index.js';
import './platform-button.js';
import './fields/platform-field.js';

const LIMITS = { name: 100, instructions: 8000 };

export class FlowUiAssistantCreate extends PlatformElement {
    static override properties = {
        locale: { type: String }, createAssistant: { attribute: false },
        _draft: { state: true }, _busy: { state: true }, _failed: { state: true },
    };

    static override styles = [PlatformElement.styles, css`
        :host { display: block; min-width: 0; width: 100%; max-width: 36rem; margin-inline: auto; }
        .form { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); }
        h3 { margin: 0; font-size: var(--text-lg); font-weight: var(--font-semibold); }
        .details { display: grid; gap: var(--space-3); background: var(--bg-secondary);
            border-radius: var(--radius-lg); padding: var(--space-4); }
        p { display: flex; align-items: start; gap: var(--space-3); color: var(--text-secondary);
            margin: 0; font-size: var(--text-sm); line-height: 1.5; overflow-wrap: anywhere; }
        p > :first-child { flex-shrink: 0; margin-top: var(--space-1); }
        footer { display: flex; gap: var(--space-2); justify-content: end; flex-wrap: wrap; }
    `];

    declare locale: string;
    declare createAssistant: (payload: AssistantCreateRequest) => Promise<string | null>;
    declare private _draft: AssistantCreateRequest;
    declare private _busy: boolean;
    declare private _failed: boolean;

    constructor() {
        super();
        this.locale = 'auto';
        this._draft = { name: '', instructions: '' };
        this._busy = false;
        this._failed = false;
    }

    private get _valid() {
        const { name, instructions } = this._draft;
        return !!name.trim() && !!instructions.trim()
            && [...name.trim()].length <= LIMITS.name && [...instructions.trim()].length <= LIMITS.instructions;
    }

    private async _submit() {
        if (!this._valid || this._busy) return;
        this._busy = true;
        this._failed = false;
        try {
            const id = await this.createAssistant({
                name: this._draft.name.trim(), instructions: this._draft.instructions.trim(),
            });
            if (!id) this._failed = true;
            else if (this.isConnected) this.dispatchEvent(new CustomEvent('assistant-created', { detail: id }));
        } catch (error) {
            this._failed = true;
            this.dispatchEvent(new CustomEvent('assistant-create-error', { detail: error }));
        } finally {
            this._busy = false;
        }
    }

    override render() {
        const locale = resolveFlowUILocale(this.locale);
        const label = (key: string) => flowUIText(locale, key);
        const field = (key: 'name' | 'instructions', limit: number) => html`
            <platform-field mode="edit" required data-field=${key}
                type=${key === 'name' ? 'string' : 'text'}
                .label=${label(key === 'name' ? 'assistant_name' : 'assistant_role')}
                .placeholder=${label(key === 'name' ? 'assistant_name_example' : 'assistant_example')}
                .value=${this._draft[key]} ?disabled=${this._busy}
                .error=${[...this._draft[key].trim()].length > limit
                    ? flowUIText(locale, 'assistant_long', { limit: String(limit) }) : ''}
                @change=${(event: CustomEvent<{value: string}>) => {
                    this._draft = { ...this._draft, [key]: event.detail.value };
                    this._failed = false;
                    this.dispatchEvent(new CustomEvent('assistant-edited'));
                }}></platform-field>`;
        return html`<div class="form" aria-busy=${this._busy}>
            <h3>${label('assistant_title')}</h3>
            ${field('name', LIMITS.name)}
            ${field('instructions', LIMITS.instructions)}
            <div class="details">
                <p>${flowUIGlyph('file-text', 16)}${label('assistant_memory')}</p>
                <p>${flowUIGlyph('folder', 16)}${label('assistant_workspace')}</p>
            </div>
            ${this._failed ? html`<p role="alert">${label('assistant_error')}</p>` : nothing}
            <footer>
                <platform-button data-action="cancel" variant="secondary" ?disabled=${this._busy}
                    @click=${() => this.dispatchEvent(new CustomEvent('assistant-cancel'))}>${label('project_cancel')}</platform-button>
                <platform-button data-action="create" variant="primary" ?disabled=${!this._valid || this._busy}
                    @click=${() => void this._submit()}>${label(this._busy ? 'assistant_saving' : 'assistant_new')}</platform-button>
            </footer>
        </div>`;
    }
}

customElements.define('flow-ui-assistant-create', FlowUiAssistantCreate);
