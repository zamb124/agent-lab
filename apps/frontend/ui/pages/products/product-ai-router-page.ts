import { resolveDocumentationHref } from '@platform/lib/utils/documentation-url.js';
import { html, svg, type CSSResultGroup, type TemplateResult } from 'lit';
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import { FrontendLeadFormModal } from '../../modals/lead-form-modal.js';
import { aiRouterStyles } from './product-ai-router.styles.js';

const prefixShares = [0, 50, 80] as const;
const writeExamples = { off: 0, short: 1.25, long: 2.5 } as const;
type WriteExample = keyof typeof writeExamples;
const arms = [-1, 0, 1] as const;

export class ProductAiRouterPage extends ProductLandingPage {
    static override productKey = 'ai-router';
    static override styles: CSSResultGroup = [ProductLandingPage.styles, aiRouterStyles];
    static override properties = { managed: { state: true }, share: { state: true }, write: { state: true } };
    static override reading = true;
    declare private managed: boolean;
    declare private share: number;
    declare private write: WriteExample;

    constructor() {
        super();
        this.managed = false;
        this.share = 80;
        this.write = 'off';
    }

    override _handleProductCtaClick = () => {
        this.openModal(FrontendLeadFormModal, {
            initialProduct: ProductAiRouterPage.productKey,
            initialComment: this._t(this.managed ? 'lead_managed' : 'lead_byok'),
        });
    };

    private _constellation() {
        return html`<svg class="routing" viewBox="0 0 540 272" aria-hidden="true">
            <defs>
                <linearGradient id="route-arm" href="#signal" gradientUnits="userSpaceOnUse" x1="-238" x2="238"/>
                <linearGradient id="signal">
                    <stop class="cyan"/><stop offset=".55" class="violet"/><stop offset="1" class="pink"/>
                </linearGradient>
            </defs>
            <g transform="translate(270 136)" fill="none">
                ${Array.from({ length: 24 }, (_, i) => svg`
                    <ellipse rx="114" ry="55" transform=${`rotate(${i * 7.5})`} stroke="url(#signal)" opacity=".25"/>`)}
                ${arms.map((i) => svg`
                    <path stroke="url(#route-arm)" stroke-width="2"
                        d=${`M-238 ${i*93} C-116 ${i*93} -178 0 -52 0 H52 C178 0 116 ${i*93} 238 ${i*93}`}/>
                    <circle cx="-238" cy=${i*93} r="6" fill="var(--marketing-cosmic-cyan)"/>
                    <circle cx="238" cy=${i*93} r="6" fill="var(--marketing-cosmic-magenta)"/>`)}
                <path class="core" d="M0 -56 49 -28V28L0 56 -49 28V-28Z" stroke="url(#signal)" stroke-width="3"/>
                <path d="M-25 0 H-12 C8 0 0 -20 24 -20 M-12 0 H24 M-12 0 C8 0 0 20 24 20"
                    stroke="url(#signal)" stroke-linecap="round" stroke-width="6"/>
            </g>
        </svg>`;
    }

    private _hero() {
        return html`<section class="router-block intro" data-cosmic-chapter data-cosmic-hue="196"
            data-cosmic-label=${this._t('hero_badge')}>
            <div>
                <span class="eyebrow">${this._t('hero_badge')}</span>
                <h1>${this._t('hero_title')}</h1>
                <p>${this._t('hero_description')}</p>
                <div class="actions">
                    <platform-button variant="primary" class="open-console"
                        @click=${() => this._openDestination('/ai-router')}>${this._t('console')}</platform-button>
                    <platform-button variant="secondary" @click=${this._handleProductCtaClick}>${this._t('cta_try')}</platform-button>
                </div>
            </div>
            <div class="console glass-medium">
                <div class="line">
                    <code>POST /v1/chat/completions</code>
                    <a class="guide" href=${resolveDocumentationHref('/documentation/ai-router/', { locale: this._localeSel.value })}>
                        ${this._t('guide')}
                    </a>
                </div>
                ${this._constellation()}
                <div class="switch" role="group" aria-label=${this._t('payer')}>
                    ${[false,true].map(managed => html`<platform-button
                        variant=${this.managed === managed ? 'secondary' : 'ghost'}
                        aria-pressed=${String(this.managed === managed)} @click=${() => { this.managed = managed; }}>
                        ${this._t(managed ? 'managed' : 'byok')}</platform-button>`)}
                </div>
                <p class="explain" aria-live="polite">${this._t(this.managed ? 'managed_text' : 'byok_text')}</p>
                <a class="guide" href=${resolveDocumentationHref('/documentation/ai-router/#router-check-access', { locale: this._localeSel.value })}>
                    ${this._t('check_access')}
                </a>
            </div>
        </section>`;
    }

    private _cache() {
        const money = new Intl.NumberFormat(this._localeSel.value, {
            style: 'currency', currency: 'RUB', currencyDisplay: 'narrowSymbol',
        });
        const tokens = new Intl.NumberFormat(this._localeSel.value);
        const total = 10000;
        const cached = total * this.share / 100;
        const written = this.write === 'off' ? 0 : 1000;
        const fresh = total - cached - written;
        const price = (fresh + cached * 0.25 + written * writeExamples[this.write]) / 1000;
        const difference = total / 1000 - price;
        const breakdown = { read: cached, written, new: fresh };
        return html`<section class="router-block cache" data-cosmic-chapter data-cosmic-hue="263"
            data-cosmic-label=${this._t('cache_title')}>
            <div>
                <span class="eyebrow">${this._t('cache_label')}</span>
                <h2>${this._t('cache_title')}</h2>
                <p>${this._t('cache_description')}</p>
                <p class="note">${this._t('assumption')}</p>
                <a class="guide" href=${resolveDocumentationHref('/documentation/ai-router/#router-find-charge', { locale: this._localeSel.value })}>
                    ${this._t('find_charge')}
                </a>
            </div>
            <div class="console glass-medium">
                <div class="line"><strong>${this._t('share')}</strong>
                    <div class="switch" role="group" aria-label=${this._t('share')}>
                    ${prefixShares.map(n => html`<platform-button density="compact"
                        variant=${this.share === n ? 'secondary' : 'ghost'}
                        aria-pressed=${String(this.share === n)} @click=${() => { this.share = n; }}>${n}%</platform-button>`)}
                    </div>
                </div>
                <div class="line"><strong>${this._t('write')}</strong>
                    <div class="switch writes" role="group" aria-label=${this._t('write')}>
                        ${(Object.keys(writeExamples) as WriteExample[]).map(key => html`<platform-button density="compact"
                            variant=${this.write === key ? 'secondary' : 'ghost'}
                            aria-pressed=${String(this.write === key)} @click=${() => { this.write = key; }}>
                            ${this._t('write_' + key)}</platform-button>`)}
                    </div>
                </div>
                <div aria-live="polite" aria-atomic="true">
                    <div class="segments" aria-hidden="true">${Object.entries(breakdown).map(([kind, count]) =>
                        Array.from({ length: count / 500 }, () => html`<i class=${kind}></i>`))}</div>
                    ${Object.entries(breakdown).map(([kind, count]) => html`
                        <div class="line count"><span><i class=${kind}></i>${this._t(kind)}</span><strong>${tokens.format(count)}</strong></div>`)}
                    <div class="line price"><span>${this._t('input')}</span><strong>${money.format(price)}</strong></div>
                    <div class=${difference < 0 ? 'line extra' : 'line saving'}>
                        <span>${this._t(difference < 0 ? 'extra' : 'saving')}</span><strong>${money.format(Math.abs(difference))}</strong>
                    </div>
                    ${this.managed ? html`<p class="note">${this._t('managed_note')}</p>`
                        : html`<div class="line fee"><span>${this._t('proxy_fee')}</span><strong>${money.format(0)}</strong></div>`}
                </div>
            </div>
        </section>`;
    }

    protected override _renderSections(): TemplateResult[] {
        return [
            this._hero(),
            html`<section class="router-block connections">
                <h2>${this._t('connections')}</h2>
                <div class="columns">${['provider', 'knowledge', 'team'].map((item, index) => html`
                    <article><span class="eyebrow">0${index+1}</span>
                        <h3>${this._t(item)}</h3><p>${this._t(item + '_text')}</p></article>`)}
                </div>
            </section>`,
            this._cache(),
            this._renderFaq(),
            this._renderCta(this._t('cta_try')),
        ];
    }
}

customElements.define('product-ai-router-page', ProductAiRouterPage);
