import { memoryBankEntry, memoryCatalogEntry } from '@platform/lib/utils/memory-entry.js';
import { html, nothing, svg, type CSSResultGroup, type TemplateResult } from 'lit';
import { getDocumentationBasePath } from '@platform/lib/utils/documentation-url.js';
import { ProductLandingPage, type ProductLandingServiceEntry } from '../../components/product-landing/product-landing-page.js';
import {
    landFlowsMemoryEntityUrl, landFlowsMemoryFeedUrl, landFlowsMemoryGraphUrl, landFlowsMemoryRecallUrl,
} from '../../_helpers/land-product-images.js';
import plan from '../../../../../core/billing/memory_allowance.json' with { type: 'json' };
import '../../../../networkle/ui/components/networkle-memory-connect.js';
import { memoryStyles } from './product-memory.styles.js';

// Focus within the scrollable range. Keep the start of the text in view on narrow screens.
const screens = [
    { src: landFlowsMemoryGraphUrl, x: .6, y: .46 },
    { src: landFlowsMemoryFeedUrl, x: .64, y: .44 },
    { src: landFlowsMemoryEntityUrl, x: .63, y: .60, textStart: .395 },
    { src: landFlowsMemoryRecallUrl, x: .50, y: .65, textStart: .205 },
] as const;
const evidence = ['fact', 'observation', 'action', 'pattern', 'reference'] as const;
const timeline = [
    { date: 1, status: 'initial', source: 1 },
    { date: 2, status: 'updated', source: 2 },
    { date: 2, status: 'updated', source: 2 },
    { date: 3, status: 'missing', source: 3 },
] as const;

// A deterministic projection keeps the server snapshot and the hydrated view identical.
function orbit(index: number) {
    const angle = index * Math.PI / 46;
    const radius = 204 + 22 * Math.cos(angle * 6);
    const depth = 126 + 40 * Math.sin(angle * 4);
    const tilt = index * 180 / 46;
    const t = index * 2.4;
    const x = radius * Math.cos(t);
    const y = depth * Math.sin(t);
    return svg`<g transform="rotate(${tilt})">
        <ellipse rx=${radius} ry=${depth} fill="none" stroke="url(#spectrum)"
            stroke-width=${index % 6 === 0 ? 1.35 : 0.7} opacity=${index % 6 === 0 ? 0.8 : 0.42}/>
        <circle cx=${x.toFixed(2)} cy=${y.toFixed(2)} r=${index % 6 === 0 ? 4 : 1.8} fill="currentColor"/>
    </g>`;
}

class ProductMemoryPage extends ProductLandingPage {
    static override productKey = 'memory';
    static override serviceEntry: ProductLandingServiceEntry = 'networkle';
    static override entrySuffix = memoryBankEntry;
    static override reading = true;
    static override faqCount = 6;
    static override styles: CSSResultGroup = [ProductLandingPage.styles, memoryStyles];
    static override properties = {
        step: { state: true }, withoutMemory: { state: true }, record: { state: true },
        overview: { state: true }, screen: { state: true },
    };
    declare private withoutMemory: boolean;
    declare private step: number;
    declare private record: number;
    declare private overview: boolean;
    declare private screen: number;

    constructor() {
        super();
        this.step = 2;
        this.withoutMemory = false;
        this.record = 1;
        this.overview = false;
        this.screen = 0;
    }

    private get docs() {
        return getDocumentationBasePath({ locale: this._localeSel.value });
    }

    private _choices(count: number, current: number, key: string, label: string, select: (value: number) => void) {
        return html`<div class="choices" role="group" aria-label=${this._t(label)}>
            ${Array.from({ length: count }, (_, i) => html`
                <platform-button variant=${i === current ? 'secondary' : 'ghost'}
                    aria-pressed=${String(i === current)} @click=${() => select(i)}>
                    ${this._t(`${key}${i + 1}`)}
                </platform-button>`)}
        </div>`;
    }

    private _focusConnection() {
        const panel = this.renderRoot.querySelector<HTMLElement>('#memory-connect');
        panel?.focus({ preventScroll: true });
        panel?.scrollIntoView({ block: 'center' });
    }

    private _selectStep(step: number) {
        this.step = step;
        this.withoutMemory = false;
    }

    private _message(index: 0 | 1) {
        const previous = index === 0 && this.step > 0;
        const date = this._t(`date${index + 1}`);
        return html`<button type="button" class="satellite ${index === 0 ? 'subject' : 'moment'}"
            aria-pressed=${String(this.step === index)}
            @click=${() => {
                this._selectStep(index);
                const proof = this.renderRoot.querySelector('.timeline details');
                proof?.toggleAttribute('open', true);
                if (proof && proof.getBoundingClientRect().bottom > window.innerHeight) {
                    proof.scrollIntoView({ block: 'nearest' });
                }
            }}>
            <span>${this._t(`point${index + 1}`)} ↗</span>
            ${previous ? html`<s>${date}</s>` : html`<strong>${date}</strong>`}
        </button>`;
    }

    private _story() {
        const state = timeline[this.step];
        if (!state) throw new Error('Invalid memory timeline step');
        return html`
            <section class="memory-hero">
                <div class="intro">
                    <span class="eyebrow">${this._t('hero_badge')}</span>
                    <h1>${this._t('hero_title')}</h1>
                    <p>${this._t('hero_description')}</p>
                    <div class="actions">
                        <platform-button variant="primary" @click=${this._handleProductCtaClick}>${this._t('cta_try')}</platform-button>
                        <platform-button class="open-catalog" variant="secondary" @click=${() => this._openService(memoryCatalogEntry)}>
                            ${this._t('open_catalog')}
                        </platform-button>
                    </div>
                    ${this._renderAccessNote()}
                    <div class="quick">
                        <platform-button density="compact" variant="ghost" @click=${this._focusConnection}>
                            ${this._t('quick')} ↓
                        </platform-button>
                        <a href=${this.docs + 'memory/'}>${this._t('docs')} ↗</a>
                        <span>${this.t(this._translationKey('included'), {
                            count: new Intl.NumberFormat(this._localeSel.value).format(plan.searches),
                        })}</span>
                    </div>
                </div>
                <div class="constellation" data-phase=${this.step} ?data-disconnected=${this.withoutMemory}>
                    <svg viewBox="-258 -242 516 484" aria-hidden="true">
                        <defs>
                            <linearGradient id="spectrum" x1="0%" y1="100%" x2="100%" y2="0%">
                                <stop class="cyan"/><stop offset=".5" class="violet"/><stop offset="1" class="pink"/>
                            </linearGradient>
                        </defs>
                        <g class="halo">
                            <circle r="156"/><circle r="200"/>
                        </g>
                        <g class="orbits">${Array.from({ length: 46 }, (_, i) => orbit(i))}</g>
                        <g class="links">
                            <path class="first" d="M-164 -130 Q-162 -50 -92 -31"/>
                            <path class="latest" d="M162 139 Q166 59 92 31"/>
                            <circle cx="-92" cy="-31" r="3"/><circle cx="92" cy="31" r="3"/>
                        </g>
                    </svg>
                    <div class="signal">
                        <span>${this._t(this.withoutMemory ? 'stage3' : state.status)}</span>
                        <strong>${this._t(this.withoutMemory ? 'no_date' : `date${state.date}`)}</strong>
                    </div>
                    ${this._message(0)}
                    ${this._message(1)}
                </div>
                <div class="timeline glass-medium">
                    <div class="row">
                        <span class="eyebrow">${this._t('case')}</span>
                        ${this.step === 2 ? html`<div class="compare">
                            ${this._choices(2, Number(!this.withoutMemory), 'mode', 'compare', i => { this.withoutMemory = i === 0; })}
                        </div>` : nothing}
                        ${this._choices(timeline.length, this.step, 'stage', 'story', i => this._selectStep(i))}
                    </div>
                    <div class="row">
                        <div aria-live="polite" aria-atomic="true">
                            <h2>${this._t(`question${this.step + 1}`)}</h2>
                            <p>${this._t(this.withoutMemory ? 'no_context' : `answer${this.step + 1}`)}</p>
                        </div>
                        <platform-button variant="secondary" @click=${() => this._selectStep((this.step + 1) % timeline.length)}>
                            ${this._t(`next${this.step + 1}`)} →
                        </platform-button>
                    </div>
                    <details open>
                        <summary>${this._t(this.withoutMemory ? 'why' : 'source')}</summary>
                        <p>${this._t(this.withoutMemory ? 'no_proof' : `proof${state.source}`)}</p>
                    </details>
                </div>
            </section>`;
    }

    private _evidence() {
        return html`<section class="memory-block evidence">
            <span class="eyebrow">${this._t('structure')}</span>
            <h2>${this._t('bank_title')}</h2>
            <p>${this._t('bank_intro')}</p>
            <div class="graph">
                <div class="nodes" role="group" aria-label=${this._t('structure')}>
                    ${evidence.map((key, index) => html`
                        <button type="button" aria-pressed=${String(index === this.record)}
                            @click=${() => { this.record = index; }}>
                            <span>0${index + 1}</span> ${this._t(key)}
                        </button>`)}
                </div>
                <svg viewBox="0 0 240 300" preserveAspectRatio="none" aria-hidden="true">
                    ${evidence.map((_, index) => {
                        const y = index * 60 + 30;
                        return svg`<g class=${index === this.record ? 'active' : ''}>
                            <path d="M0 ${y} C122 ${y} 116 150 240 150"/>
                            <circle cy=${y} r="4"/>
                        </g>`;
                    })}
                    <path class="downlink" d="M240 150 V300"/>
                    <circle cx="240" cy="150" r="13"/><circle cx="240" cy="150" r="5"/>
                    <circle class="downlink" cx="240" cy="300" r="6"/>
                </svg>
                <div class="reading" aria-live="polite" aria-atomic="true">
                    ${evidence.map((key, index) => html`<article ?hidden=${index !== this.record}>
                        <span class="eyebrow">${this._t(key + '_origin')}</span>
                        <h3>${this._t(key + '_example')}</h3>
                        <p>${this._t(key + '_detail')}</p>
                    </article>`)}
                </div>
            </div>
        </section>`;
    }

    private _focusShot() {
        const frame = this.renderRoot.querySelector<HTMLElement>('.tour .frame');
        const shot = screens[this.screen];
        if (!frame || !shot) return;
        const left = (frame.scrollWidth - frame.clientWidth) * shot.x;
        frame.scrollLeft = 'textStart' in shot ? Math.min(left, frame.scrollWidth * shot.textStart) : left;
        frame.scrollTop = (frame.scrollHeight - frame.clientHeight) * shot.y;
    }

    override updated(changed: Map<string, unknown>): void {
        super.updated(changed);
        if (changed.has('screen') || changed.has('overview')) this._focusShot();
    }

    private _showcase() {
        const image = screens[this.screen]?.src;
        if (!image) throw new Error('Invalid memory image');
        const number = this.screen + 1;
        return html`<section class="memory-block tour">
            <span class="eyebrow">${this._t('inside')}</span>
            <h2>${this._t('screens')}</h2>
            <p>${this._t('screens_desc')}</p>
            ${this._choices(screens.length, this.screen, 'screen', 'screens', index => { this.screen = index; })}
            <figure class="marketing-hero-shot" data-shot=${number} ?data-overview=${this.overview}>
                <figcaption>
                    <div aria-live="polite" aria-atomic="true">
                        <span class="eyebrow">0${number} / 0${screens.length}</span>
                        <strong>${this._t(`caption${number}`)}</strong>
                    </div>
                    <platform-button variant="secondary" density="compact" class="magnify"
                        aria-pressed=${String(!this.overview)}
                        @click=${() => { this.overview = !this.overview; }}>
                        ${this._t(this.overview ? 'zoom_in' : 'zoom_out')}
                    </platform-button>
                </figcaption>
                <div class="frame" role="region" tabindex=${this.overview ? '-1' : '0'}
                    aria-label=${this._t(this.overview ? `alt${number}` : 'pan')}>
                    <img loading="lazy" decoding="async" width="1440" height="900" src=${image}
                        @load=${this._focusShot} alt=${this._t(`alt${number}`)}>
                </div>
                <div class="tour-footer">
                    <a href=${image} target="_blank" rel="noopener">${this._t('open_image')} ↗</a>
                    <platform-button variant="ghost" density="compact" class="continue"
                        @click=${() => { this.screen = number % screens.length; }}>
                        ${this._t(`screen${number % screens.length + 1}`)} →
                    </platform-button>
                </div>
            </figure>
            <a href=${(this._localeSel.value === 'en' ? '/en' : '') + '/blog/ai-agent-memory'}>${this._t('technology')} ↗</a>
        </section>`;
    }

    private _allowance() {
        const metrics = [
            [plan.searches, 'searches'],
            [plan.writes, 'writes'],
            [plan.storage_mib, 'storage'],
        ] as const;
        const format = new Intl.NumberFormat(this._localeSel.value);
        return html`<section class="memory-block trial">
            <span class="eyebrow">${this._t('cloud')}</span>
            <h2>${this._t('free_plan')}</h2>
            <dl>${metrics.map(([value, key]) => html`<div>
                <dt>${this._t(key)}</dt>
                <dd>${format.format(value)}</dd>
            </div>`)}</dl>
            <p>${this.t(this._translationKey('renewal'), { kib: String(plan.write_kib) })}</p>
            <a href=${this.docs + 'memory/api/#limits'}>${this._t('counting')} ↗</a>
        </section>`;
    }

    private _connections() {
        const paths = [
            ['own', 'scenarios/' + this._t('guide1_path')],
            ['ready', 'scenarios/' + this._t('guide2_path')],
            ['api', 'memory/api'],
            ['mcp', 'memory/mcp'],
        ] as const;
        return html`<section class="memory-block">
            <span class="eyebrow">${this._t('connect')}</span>
            <h2>${this._t('choose')}</h2>
            <platform-button variant="secondary" icon="book-open" aria-label=${this._t('catalog_cta')} @click=${() => this._openService(memoryCatalogEntry)}>
                ${this._t('catalog_cta')}
            </platform-button>
            <networkle-memory-connect class="glass-medium" id="memory-connect" tabindex="-1"></networkle-memory-connect>
            <div class="routes">
                ${paths.map(([key, path]) => html`<a href=${this.docs + path + '/'}>
                    <strong>${this._t(key)} ↗</strong>
                    <p>${this._t(key + '_text')}</p>
                </a>`)}
            </div>
        </section>`;
    }

    protected override _renderSections(): TemplateResult[] {
        return [
            this._story(),
            this._evidence(),
            this._showcase(),
            html`<h2 class="memory-heading">${this._t('uses')}</h2>`,
            this._renderFeatures(),
            this._connections(),
            this._allowance(),
            this._renderFaq(),
            this._renderCta(this._t('cta_button'), {
                href: this._localeSel.value === 'en' ? '/en/products/networkle' : '/products/networkle',
                title: this._t('back_home'),
            }),
        ];
    }
}

customElements.define('product-memory-page', ProductMemoryPage);
