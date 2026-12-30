import { css, html, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { formatPlatformDate } from '../utils/format-platform-date.js';
import { loadAgreementPage, type AgreementCopy } from '../events/effects/agreement.effect.js';
import { agreementStyles } from './agreement.styles.js';

const PAGE_SIZE = 5;

/** Keep private copies local to the authenticated profile, outside shared event history. */
export class AgreementArchive extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties: PropertyDeclarations = {
        actor: { type: String, attribute: false },
        locale: { type: String, attribute: false },
    };
    static override styles: CSSResultGroup = [PlatformElement.styles, agreementStyles, css`
        :host { display: block; min-width: 0; }
        .archive { padding: var(--space-3); border: 1px solid var(--glass-border-subtle);
            border-radius: var(--radius-md); }
        summary { padding-block: var(--space-2); cursor: pointer; font-weight: 600; }
        .entry { border-top: 1px solid var(--glass-border-subtle); }
        time, .note { overflow-wrap: anywhere; display: block; font-size: var(--text-sm); color: var(--text-secondary);
            font-weight: 400; margin-block: var(--space-1); }
        nav { display: flex; justify-content: space-between; gap: var(--space-2); flex-wrap: wrap; }
        .entry summary > span { min-width: 0; color: inherit; }
        .entry summary time { line-height: 1.4; }
        .agreement .print, .save {
            width: 100%; box-sizing: border-box; text-decoration: none;
            margin-block: var(--space-2); min-height: 44px; height: auto; max-width: 100%;
            white-space: normal; text-wrap: balance; overflow-wrap: anywhere; line-height: 1.4;
        }
        @media (max-width: 480px) {
            .agreement-text { max-height: min(25dvh, 12rem); }
        }
        .proof summary { font-size: var(--text-sm); font-weight: 500; }
        .archive :is(summary, .agreement-text, .save, .print):focus-visible {
            outline: 2px solid var(--accent); outline-offset: 2px;
        }
        code { font-size: var(--text-xs); }
        [role=alert] { color: var(--error); }
    `];

    declare actor: string;
    declare locale: string;
    private generation = 0;
    private page = 0;
    private busy = false;
    private failed = false;
    private items: AgreementCopy[] | null = null;

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (changed.has('actor')) this.reset();
    }

    override disconnectedCallback() {
        this.reset();
        super.disconnectedCallback();
    }

    private reset() {
        this.generation++;
        this.page = 0;
        this.items = null;
        this.busy = this.failed = false;
        this.shadowRoot?.querySelector<HTMLDetailsElement>('.archive')?.removeAttribute('open');
    }

    private async load(page: number) {
        if (!this.actor) {
            this.items = [];
            this.requestUpdate();
            return;
        }
        const generation = ++this.generation;
        this.busy = true;
        this.failed = false;
        this.page = page;
        this.items = null;
        this.requestUpdate();
        try {
            const data = await loadAgreementPage(this.actor, page * PAGE_SIZE, PAGE_SIZE + 1);
            if (generation === this.generation) this.items = data;
        } catch {
            if (generation === this.generation) this.failed = true;
        } finally {
            if (generation === this.generation) {
                this.busy = false;
                this.requestUpdate();
            }
        }
    }

    private download(copy: AgreementCopy) {
        const url = URL.createObjectURL(new Blob([copy.download], { type: 'application/json' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = 'Linnex-' + copy.id.replace(':', '-') + '.json';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    private entry(copy: AgreementCopy) {
        const date = formatPlatformDate(copy.time, this.locale, {
            year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit',
            minute: '2-digit', second: '2-digit', timeZoneName: 'short',
        });
        return html`<details class="entry">
            <summary>
                <span>${this.t('agreement.' + copy.kind)} · ${copy.name}
                    <time datetime=${copy.time}>${date}</time>
                </span>
            </summary>
            <div class="agreement-text" tabindex="0">${copy.text}</div>
            <p class="note">${this.t('agreement.action')} · ${copy.action}</p>
            <a class="btn btn-primary print" href=${copy.pdf} download>${this.t('agreement.pdf')}</a>
            <details class="proof">
                <summary>${this.t('agreement.proof')}</summary>
                <code>SHA-256 · ${copy.sha256}</code>
                <button type="button" class="btn btn-secondary save" @click=${() => this.download(copy)}>
                    ${this.t('agreement.receipt')}
                </button>
            </details>
        </details>`;
    }

    override render() {
        return html`<details class="archive" @toggle=${(event: Event) => {
            if (!(event.currentTarget instanceof HTMLDetailsElement)) return;
            if (event.currentTarget.open) void this.load(0);
            else { this.reset(); this.requestUpdate(); }
        }}>
            <summary>${this.t('agreement.history')}</summary>
            <div class="agreement" aria-busy=${this.busy}>
                ${this.busy ? html`<p role="status">${this.t('agreement.loading')}</p>` : nothing}
                ${this.failed ? html`<p role="alert">${this.t('agreement.failed')}</p>
                    <button class="btn btn-ghost" type="button" @click=${() => this.load(this.page)}>
                        ${this.t('agreement.reload')}
                    </button>` : nothing}
                ${this.items?.length === 0 ? html`<p class="note">${this.t('agreement.empty')}</p>` : nothing}
                ${this.items?.slice(0, PAGE_SIZE).map(copy => this.entry(copy))}
                <nav>
                    ${this.page > 0 ? html`<button class="btn btn-ghost" type="button" ?disabled=${this.busy}
                        @click=${() => this.load(this.page - 1)}>${this.t('agreement.newer')}</button>` : nothing}
                    ${this.items && this.items.length > PAGE_SIZE ? html`<button class="btn btn-ghost"
                        type="button" @click=${() => this.load(this.page + 1)}>${this.t('agreement.older')}</button>` : nothing}
                </nav>
            </div>
        </details>`;
    }
}

customElements.define('platform-agreement-archive', AgreementArchive);
