import { buildFrontendPublicPath } from '@platform/lib/utils/build-service-entry-url.js';
import { memoryKeyEntry } from '@platform/lib/utils/memory-entry.js';
import { css, html, nothing } from 'lit';
import clients from '../../../../core/identity/mcp_clients.json' with { type: 'json' };
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { MemoryPublicationRef } from '@platform/lib/events/wire/networkle.gen.js';
import { getDocumentationBasePath } from '@platform/lib/utils/documentation-url.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';

import { memoryCurl, memorySearch, type MemorySearch } from '../_helpers/memory-query.js';
import './networkle-memory-code.js';
import './networkle-memory-probe.js';

type Protocol = 'api' | 'mcp' | 'test';

/** Shared by the product page, NetWorkle sidebar and Flows resource picker. */
export class NetworkleMemoryConnect extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = {
        bank: { type: String }, publication: { attribute: false },
        protocol: { state: true }, request: { state: true },
        startWithTest: { type: Boolean, attribute: 'start-with-test' },
    };
    declare bank?: string;
    declare publication?: MemoryPublicationRef;
    private declare protocol?: Protocol;
    private declare request?: MemorySearch | null;
    private readonly user = this.select(state => state.auth.user);
    private owner?: string;
    private visitedTest = false;
    declare startWithTest: boolean;
    private readonly locale = this.select(state => state.i18n.locale);

    constructor() {
        super();
        this.startWithTest = false;
    }

    static override styles = [PlatformElement.styles, css`
        :host { display: block; min-width: 0; container-type: inline-size; text-align: start; }
        networkle-memory-probe[hidden] { display: none; }
        section { display: grid; gap: var(--space-3); min-width: 0; }
        footer { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
        nav { display: flex; flex-wrap: wrap; gap: var(--space-1); }
        .editors { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
        .editors a {
            border: 1px solid var(--glass-border-strong); border-radius: var(--radius-md);
            padding: var(--space-2) var(--space-3); text-decoration: none; color: var(--text-primary);
            font-size: var(--text-sm); font-weight: var(--font-medium);
        }
        .editors a:is(:hover, :focus-visible) { color: var(--accent); border-color: currentColor; }
        p, footer { font-size: var(--text-sm); line-height: 1.5; margin: 0; color: var(--text-secondary); }
        a { color: var(--accent); text-underline-offset: .2em; }
        @container (width < 24rem) {
            .editors { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
            .editors p { grid-column: 1 / -1; }
            .editors a { text-align: center; padding-inline: var(--space-1); font-size: var(--text-xs); }
            p, footer { font-size: var(--text-xs); }
        }
    `];

    override willUpdate(changed: Map<string, unknown>) {
        super.willUpdate(changed);
        const owner = JSON.stringify([
            this.user.value?.company_id, this.user.value?.user_id, this.bank,
            this.publication?.publication_id, this.publication?.revision,
        ]);
        if (owner !== this.owner) {
            this.owner = owner;
            this.request = null;
            this.visitedTest = false;
        }
        if (this.protocol === 'test' || this.startWithTest) this.visitedTest = true;
    }

    override render() {
        const origin = getPlatformBrandBootstrap()?.apexOrigin ?? location.origin;
        const scoped = Boolean(this.bank || this.publication);
        const tabs: Protocol[] = scoped ? ['mcp', 'api', 'test'] : ['mcp', 'api'];
        const preferred = this.protocol ?? (this.startWithTest ? 'test' : 'mcp');
        const protocol = !scoped && preferred === 'test' ? 'mcp' : preferred;
        const testing = protocol === 'test';
        const api = protocol === 'api';
        const docs = getDocumentationBasePath({ locale: this.locale.value });
        const destination = this.publication ?? { namespace: this.bank };
        const search = api && scoped ? this.request ?? memorySearch(destination, this.t('memory_connect.query')) : undefined;
        const value = api ? memoryCurl(origin, search) : new URL(clients.resource_path, location.origin).href;
        const hint = this.request ? 'replay' : scoped ? 'search' : 'catalog';
        return html`<section aria-label=${this.t('memory_connect.title')}>
            <nav aria-label=${this.t('memory_connect.title')}>
                ${tabs.map(item => html`
                    <platform-button density="compact" variant=${item === protocol ? 'secondary' : 'ghost'}
                        aria-pressed=${String(item === protocol)} data-protocol=${item}
                        @click=${() => { this.protocol = item; }}>
                        ${item === 'test' ? this.t('memory_probe.run') : item === 'api' ? 'HTTP API' : 'MCP'}
                    </platform-button>`)}
            </nav>
            ${scoped && this.visitedTest ? html`
                <networkle-memory-probe .config=${destination} .suspended=${!testing} ?hidden=${!testing}
                    @probe-result=${(event: CustomEvent<MemorySearch | null>) => {
                        event.stopPropagation();
                        this.request = event.detail;
                    }}></networkle-memory-probe>` : nothing}
            ${testing ? nothing : html`
                ${api ? nothing : html`<div class="editors">
                    <p>${this.t('memory_connect.install')}</p>
                    ${Object.keys(clients.editors).map(name => html`
                        <a href=${buildFrontendPublicPath('/frontend/api/public/mcp/install?editor=' + encodeURIComponent(name))}
                            rel="nofollow">${name} ↗</a>`)}
                </div>`}
                <networkle-memory-code .text=${value} .format=${protocol}></networkle-memory-code>
                <p>${this.t('memory_connect.' + (api ? hint : 'oauth'))}</p>
                <footer>
                    ${api ? html`<a href=${buildFrontendPublicPath(memoryKeyEntry)} target="_blank" rel="noopener nofollow">${this.t('memory_connect.keys')}</a>` : nothing}
                    <a href=${docs + 'memory/' + protocol + '/'}>${this.t('memory_connect.guide')} ↗</a>
                </footer>`}
        </section>`;
    }
}
customElements.define('networkle-memory-connect', NetworkleMemoryConnect);
