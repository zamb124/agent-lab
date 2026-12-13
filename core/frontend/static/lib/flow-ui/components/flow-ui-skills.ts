import { LitElement, css, html, nothing, type PropertyValues } from 'lit';
import type { FlowUIClient } from '../runtime/flow-ui-client.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { flowUIText } from '../utils/text.js';
import '../../components/fields/platform-field.js';

type Catalog = Awaited<ReturnType<FlowUIClient['skillCatalog']>>;

/** The report belongs to one authenticated chat. Fetch only while the dialog is open. */
export class FlowUISkills extends LitElement {
    static override properties = {
        client: { attribute: false }, locale: { type: String },
        _catalog: { state: true }, _error: { state: true }, _query: { state: true },
    };
    declare client: FlowUIClient;
    declare locale: string;
    private declare _catalog: Catalog | null;
    private declare _error: boolean;
    private declare _query: string;
    private _request?: AbortController;

    static override styles = css`
        :host { display: block; pointer-events: auto; }
        button { display: grid; place-items: center; height: 36px; width: 36px; border: 1px solid var(--flow-ui-border);
            border-radius: 50%; background: var(--flow-ui-surface); color: var(--flow-ui-text); cursor: pointer; }
        button:hover { background: var(--flow-ui-surface-hover); }
        .fu-glyph { filter: var(--flow-ui-glyph-filter); }
        :focus-visible { outline: 2px solid var(--flow-ui-accent); outline-offset: 2px; }
        dialog { width: min(480px, 88vw); max-height: 82dvh; overflow: auto; color: var(--flow-ui-text);
            background: var(--flow-ui-panel-strong); border: 1px solid var(--flow-ui-border); box-sizing: border-box;
            border-radius: var(--radius-xl); box-shadow: var(--flow-ui-panel-shadow); padding: var(--space-4);
            font: var(--flow-ui-font-size-sm)/1.5 var(--font-sans); overflow-wrap: anywhere; }
        dialog::backdrop { background: color-mix(in srgb, var(--text-primary) 18%, transparent); }
        header, summary { display: flex; align-items: center; gap: var(--space-2); }
        h2 { margin: 0; flex: 1; font-size: var(--text-lg); }
        p, small { color: var(--text-secondary); }
        details { border-bottom: 1px solid var(--flow-ui-border); }
        summary { cursor: pointer; min-height: 44px; }
        summary span { flex: 1; }
        details[open] summary .fu-glyph { transform: rotate(180deg); }
        code { display: inline-block; max-width: 100%; margin: 0 var(--space-1) var(--space-1) 0;
            padding: var(--space-1); border-radius: var(--radius-sm); background: var(--flow-ui-surface-hover); }
        @media (pointer: coarse) { button { width: 44px; height: 44px; } }
    `;

    private get _dialog() { return this.renderRoot.querySelector('dialog'); }

    private _clear() {
        this._request?.abort();
        this._catalog = null;
        this._query = '';
        this._error = false;
    }

    override disconnectedCallback() {
        this._clear();
        super.disconnectedCallback();
    }

    protected override updated(changed: PropertyValues) {
        if (changed.has('client') && this._dialog?.open) this._dialog.close();
    }

    private async _load() {
        this._clear();
        const request = new AbortController();
        this._request = request;
        if (!this._dialog?.open) this._dialog?.showModal();
        try {
            const catalog = await this.client.skillCatalog(request.signal);
            if (!request.signal.aborted) this._catalog = catalog;
        } catch {
            if (!request.signal.aborted) this._error = true;
        }
    }

    override render() {
        const skillText = (key: string, count = 0) => flowUIText(this.locale, key, { count: String(count) });
        const catalog = this._catalog;
        const query = this._query?.trim().toLowerCase();
        const skills = catalog?.skills.filter(skill => !query || [skill.name, ...skill.actions]
            .some(name => name.toLowerCase().includes(query))) ?? [];
        return html`<button class="trigger" aria-label=${skillText('skills_title')} title=${skillText('skills_title')}
            aria-haspopup="dialog" @click=${this._load}>${flowUIGlyph('list', 18)}</button>
            <dialog aria-labelledby="skills-heading" @close=${this._clear}>
                <header><h2 id="skills-heading">${skillText('skills_title')}</h2>
                    <button aria-label=${skillText('sessions_refresh')} @click=${this._load}>${flowUIGlyph('refresh')}</button>
                    <button aria-label=${skillText('project_cancel')} @click=${() => this._dialog?.close()}>${flowUIGlyph('close')}</button>
                </header>
                ${this._error ? html`<p role="alert">${skillText('skills_failed')}</p>` : !catalog
                    ? html`<p role="status">${skillText('skills_loading')}</p>` : html`
                    <p>${skillText('skills_note')}</p>
                    ${catalog.skills.some(group => group.actions.some(name => name.startsWith('local_')))
                        ? html`<p class="desktop">${skillText('skills_' + catalog.local)}</p>` : nothing}
                    ${catalog.missing ? html`<p>${skillText('skills_missing', catalog.missing)}</p>` : nothing}
                    <platform-field type="string" mode="edit" .label=${skillText('skills_find')}
                        .value=${this._query} @change=${(event: CustomEvent<{value: string}>) => { this._query = event.detail.value; }}></platform-field>
                    ${!skills.length ? html`<p>${skillText('skills_empty')}</p>` : nothing}
                    ${skills.map(skill => html`<details>
                        <summary><span>${skill.name}</span>${skill.actions.length} ${flowUIGlyph('chevron-down')}</summary>
                        ${skill.actions.map(name => html`<code>${name}</code>`)}
                        ${skill.restricted ? html`<p>${skillText('skills_restricted', skill.restricted)}</p>` : nothing}
                        ${skill.unresolved ? html`<p>${skillText('skills_unresolved', skill.unresolved)}</p>` : nothing}
                    </details>`)}
                `}
            </dialog>`;
    }
}
if (!customElements.get('flow-ui-skills')) customElements.define('flow-ui-skills', FlowUISkills);
