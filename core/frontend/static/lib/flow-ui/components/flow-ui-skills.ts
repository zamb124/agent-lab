import { disclosureStyles } from '../../styles/shared/disclosure.styles.js';
import { chromeIconButtonStyles } from './chrome-icon-button.styles.js';
import { LitElement, css, html, nothing, type PropertyValues } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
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

    static override styles = [disclosureStyles, chromeIconButtonStyles, css`
        :host { display: block; pointer-events: auto; }
        dialog { width: min(500px, 100vw - 28px); max-width: none; max-height: 86dvh; overflow: auto; color: var(--flow-ui-text);
            background: var(--flow-ui-panel-strong); border: 1px solid var(--flow-ui-border); box-sizing: border-box;
            border-radius: var(--radius-xl); box-shadow: var(--flow-ui-panel-shadow); padding: var(--space-4);
            font: var(--flow-ui-font-size-sm)/1.5 var(--font-sans); overflow-wrap: anywhere; }
        dialog::backdrop { background: color-mix(in srgb, var(--text-primary) 18%, transparent); }
        dialog[open] { display: grid; grid-template-rows: auto minmax(0, 1fr); }
        header { display: flex; align-items: center; gap: var(--space-2); padding-block: var(--space-1); }
        .catalog { overflow: auto; overscroll-behavior: contain; }
        h2 { margin: 0; flex: 1; font-size: var(--text-lg); }
        p { color: var(--text-secondary); margin: var(--space-2) 0; }
        .desktop { color: var(--flow-ui-accent); font-weight: var(--font-medium); }
        small { font-size: var(--text-xs); color: var(--text-secondary); white-space: nowrap; }
        details[open]::details-content { display: contents; }
        details + details { border-top: 1px solid var(--flow-ui-border); }
        summary { min-height: var(--control-min-tap-target); }
        summary span { flex: 1; }
        code[data-match] { background: var(--flow-ui-accent-muted); color: var(--flow-ui-accent); }
        code { display: inline-block; max-width: 100%; margin: 0 var(--space-1) var(--space-1) 0;
            padding: var(--space-1); border-radius: var(--flow-ui-radius-inset); overflow-wrap: anywhere; box-sizing: border-box; background: var(--flow-ui-surface-hover); }
    `];

    private get _dialog() { return this.renderRoot?.querySelector('dialog'); }

    private _clear() {
        this._request?.abort();
        this._catalog = null;
        if (!this._dialog?.open || !this._request) this._query = '';
        this.toggleAttribute('open', !!this._dialog?.open);
        this._error = false;
    }

    override disconnectedCallback() {
        this._dialog?.close();
        this._clear();
        super.disconnectedCallback();
    }

    protected override updated(changed: PropertyValues) {
        if (changed.has('client') && this._dialog?.open) this._dialog.close();
    }

    private async _load() {
        if (!this._dialog?.open) this._dialog?.showModal();
        this._clear();
        const request = new AbortController();
        this._request = request;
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
        const matches = (name: string) => !!query && name.toLowerCase().includes(query);
        const skills = catalog?.skills.filter(skill => !query || matches(skill.name) || skill.actions.some(matches));
        return html`<button class="trigger chrome-icon-btn" aria-label=${skillText('skills_title')} title=${skillText('skills_title')}
            aria-haspopup="dialog" @click=${this._load}>${flowUIGlyph('list', 18)}</button>
            <dialog aria-labelledby="skills-heading" @close=${this._clear}>
                <header><h2 id="skills-heading">${skillText('skills_title')}</h2>
                    <button class="chrome-icon-btn" aria-label=${skillText('sessions_refresh')} @click=${this._load}>${flowUIGlyph('refresh')}</button>
                    <button class="chrome-icon-btn" aria-label=${skillText('close_aria')} @click=${() => this._dialog?.close()}>${flowUIGlyph('close')}</button>
                </header>
                <div class="catalog">${this._error ? html`<p role="alert">${skillText('skills_failed')}</p>` : !catalog || !skills
                    ? html`<p role="status">${skillText('skills_loading')}</p>` : html`
                    <p>${skillText('skills_note')}</p>
                    ${catalog.skills.some(group => group.actions.some(name => name.startsWith('local_')))
                        ? html`<p class="desktop">${skillText('skills_' + catalog.local)}</p>` : nothing}
                    ${catalog.missing ? html`<p>${skillText('skills_missing', catalog.missing)}</p>` : nothing}
                    <platform-field type="string" mode="edit" .label=${skillText('skills_find')}
                        .value=${this._query} @change=${(event: CustomEvent<{value: string}>) => { this._query = event.detail.value; }}></platform-field>
                    ${!skills.length ? html`<p>${skillText('skills_empty')}</p>` : nothing}
                    ${repeat(skills, skill => skill, skill => html`<details ?open=${skill.actions.some(matches)}>
                        <summary><span>${skill.name}</span><small>${skillText('skills_allowed', skill.actions.length)}</small></summary>
                        ${skill.actions.map(name => html`<code ?data-match=${matches(name)}>${name}</code>`)}
                        ${skill.restricted ? html`<p>${skillText('skills_restricted', skill.restricted)}</p>` : nothing}
                        ${skill.unresolved ? html`<p>${skillText('skills_unresolved', skill.unresolved)}</p>` : nothing}
                    </details>`)}
                `}</div>
            </dialog>`;
    }
}
if (!customElements.get('flow-ui-skills')) customElements.define('flow-ui-skills', FlowUISkills);
