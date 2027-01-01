import { css, html, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import type { BillingQuotes, BillingRate, ModelPaymentRoute, PriceKey } from '../events/wire/frontend.gen.js';
import type { retrievalStages } from '../rag/pack_search_request_options.js';
import type { StepRoute } from './llm/model-choice.js';
import { PlatformElement } from '../platform-element/index.js';
import { accountCompanyId, profileUserId } from '../utils/account-profile.js';
import { companyQuotes, conversionTerms, formatBillingRub, PRICE_REFRESH_MS, providerRate, speechRate } from '../utils/company-prices.js';
import { MOBILE_SHELL_MQ } from '../utils/viewport-breakpoints.js';
import './platform-icon.js';
import './platform-popover.js';
import type { PlatformPopover } from './platform-popover.js';

const modelKeys: PriceKey[] = [
    'input', 'output', 'usd', 'cache_read', 'cache_write', 'cache_write_5m', 'cache_write_1h',
    'cache_write_30m', 'cache_write_12h',
];
const groups: Record<string, readonly PriceKey[]> = {
    speech: ['capture', 'stt'],
    voice: ['stt', 'tts', 'vad'],
    execution: modelKeys,
    evaluation: modelKeys,
    employee: ['stt', 'tts', ...modelKeys],
    model: modelKeys,
    retrieval: ['embedding', 'rerank'],
    search: ['tinyfish', 'linkup', 'serper', 'tavily'],
    recording: ['recording', 'room'],
    indexing: ['embedding'],
    note_import: ['embedding'],
    formatting: ['embedding'],
    reflect: ['embedding', 'rerank'],
};
const modelStages: Record<string, readonly string[]> = {
    analysis: ['llm_chat'],
    summary: ['llm_summarize'],
    indexing: ['llm_vision'],
    note_import: ['llm_vision', 'llm_format_markdown'],
    formatting: ['llm_format_markdown'],
    reflect: ['llm_chat'],
};
type Mode = BillingRate['state'] | 'loading' | 'variable' | 'restricted';

function priceMode(lines: BillingRate[], variable: boolean): Mode {
    if (!lines.length) return 'unavailable';
    if (lines.some(r => r.state === 'paid')) return variable ? 'variable' : 'paid';
    if (lines.some(r => r.state === 'unavailable')) return 'unavailable';
    if (lines.some(r => r.state === 'external')) return 'external';
    if (lines.some(r => r.state === 'included')) return 'included';
    return lines.every(r => r.state === 'disabled') ? 'disabled' : 'free';
}

/** Only the authenticated shell provides this renderer. Embed and share viewers have no tariff access. */
export function renderFlowVoicePrice(companyId: string, providers: Record<string, unknown> | null) {
    return html`<platform-price-chip action="voice" compact .companyId=${companyId}
        .voiceProviders=${providers}></platform-price-chip>`;
}

/** The trigger is a sibling of the billed control. Never put it in a label or another button. */
export class PlatformPriceChip extends PlatformElement {
    static i18nNamespace = 'billing';
    static override properties: PropertyDeclarations = {
        action: { type: String },
        modelRoute: { attribute: false },
        capability: { type: String },
        expanded: { state: true },
        detailed: { type: Boolean, reflect: true },
        restricted: { type: Boolean },
        compact: { type: Boolean, reflect: true },
        draft: { type: Boolean },
        external: { type: Boolean },
        provider: { type: String },
        voiceProviders: { attribute: false },
        companyId: { attribute: false },
        model: { attribute: false },
        retrieval: { attribute: false },
        textOnly: { type: Boolean, attribute: 'text-only' },
        withAttachments: { type: Boolean, attribute: 'with-attachments' },
    };

    declare action: string;
    declare modelRoute: StepRoute | 'unavailable' | undefined;
    declare capability: string;
    declare expanded: boolean;
    declare detailed: boolean;
    declare restricted: boolean;
    declare compact: boolean;
    declare draft: boolean;
    declare external: boolean;
    declare provider: string;
    declare voiceProviders: Readonly<Record<string, unknown>> | null | undefined;
    declare companyId: string | undefined;
    declare model: string;
    declare retrieval: Partial<ReturnType<typeof retrievalStages>> | undefined;
    declare textOnly: boolean;
    declare withAttachments: boolean;

    private readonly narrow = window.matchMedia(MOBILE_SHELL_MQ);
    private readonly session = this.select(s => s.auth);
    private readonly locale = this.select(s => s.i18n.locale);
    private readonly quotes = this.useOp('frontend/billing_quotes');
    // All chips read one projection. A form with many closed price labels needs only one deadline.
    private static readonly readers = new Set<PlatformPriceChip>();
    private static refreshTimer: number | undefined;

    private static scheduleRefresh(): void {
        const first = PlatformPriceChip.readers.values().next().value;
        if (!first || first.quotes.busy || !first.quotes.state.receivedAt || document.hidden) {
            window.clearTimeout(PlatformPriceChip.refreshTimer);
            PlatformPriceChip.refreshTimer = undefined;
            return;
        }
        if (PlatformPriceChip.refreshTimer !== undefined) return;
        const age = Math.max(0, Date.now() - first.quotes.state.receivedAt);
        PlatformPriceChip.refreshTimer = window.setTimeout(() => {
            PlatformPriceChip.refreshTimer = undefined;
            if (!document.hidden) PlatformPriceChip.readers.values().next().value?.refresh(0);
        }, Math.max(0, PRICE_REFRESH_MS - age));
    }

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host {
            display:inline-flex; vertical-align:middle; line-height:1.35;
            max-inline-size:100%; margin-inline-start:var(--space-1);
        }
        :host([detailed]) { display:flex; margin:0; }
        button {
            display:inline-flex; align-items:center; justify-content:center;
            max-inline-size:100%; border:0; background:transparent; padding:0;
            transition:var(--motion-transition-colors);
            font:inherit; cursor:pointer; color:var(--accent); border-radius:var(--radius-full);
        }
        button:focus-visible { outline:var(--focus-outline); outline-offset:var(--space-1); }
        :host([compact]) .badge { padding:var(--space-1); min-height:26px; }
        :host([compact]) button {
            --_target: var(--price-chip-target, var(--control-height-micro));
            min-width:var(--_target); min-height:var(--_target);
        }
        :host([compact]) .badge-label { display:none; }
        .price-sign { position:relative; display:inline-flex; flex:none; }
        [data-mode=free] .badge { gap:var(--space-2); }
        .price-check {
            position:absolute; inset-inline-end:-3px; inset-block-end:-3px;
            display:grid; place-items:center;
            border-radius:var(--radius-full);
            background:var(--success); color:var(--bg-elevated);
        }
        .badge {
            display:inline-flex; align-items:center; gap:var(--space-1);
            min-height:22px; box-sizing:border-box; padding:2px var(--space-2);
            border-radius:var(--radius-full); background:var(--accent-subtle);
            border:1px solid color-mix(in srgb, currentColor 14%, transparent);
            font-size:var(--text-xs); font-weight:var(--font-semibold); text-align:start;
            font-variant-numeric:tabular-nums;
            transition:var(--motion-transition-colors);
        }
        button:is(:hover, :focus-visible, [aria-expanded=true]) .badge {
            border-color:color-mix(in srgb, currentColor 40%, transparent);
        }
        [data-mode=free] .badge, [data-mode=included] .badge { color:var(--success); background:var(--success-bg); }
        [data-mode=unavailable] .badge, [data-mode=disabled] .badge,
        [data-mode=loading] .badge, [data-mode=restricted] .badge { color:var(--text-secondary); background:var(--glass-tint-subtle); }
        :host([detailed]) button {
            justify-content:space-between; width:100%; border-radius:var(--radius-md);
            padding:var(--space-2); gap:var(--space-2); text-align:start;
        }
        :host([detailed]) button:hover { background:var(--glass-tint-subtle); }
        .label { font-size:var(--text-sm); font-weight:550; color:var(--text-primary); }
        .label small {
            display:block; font-size:var(--text-xs); font-weight:400;
            color:var(--text-secondary); margin-top:2px;
        }
        platform-popover::part(surface) { padding:0; max-width:calc(100vw - 24px); }
        article {
            box-sizing:border-box; width:min(344px, calc(100vw - 32px)); padding:var(--space-4);
            display:grid; gap:var(--space-3); font-family:var(--font-sans);
            text-transform:none;
            font-size:var(--text-sm); font-weight:400; text-align:start;
            line-height:1.45; color:var(--text-primary); white-space:normal;
            font-variant-numeric:tabular-nums; overflow-wrap:anywhere; letter-spacing:normal;
        }
        header { display:grid; gap:var(--space-1); }
        strong { font-size:var(--text-base); font-weight:650; }
        .payer, footer { display:flex; align-items:flex-start; gap:var(--space-2); color:var(--text-secondary); }
        platform-icon { flex:none; }
        .payer platform-icon, footer platform-icon { margin-block-start:3px; }
        .primary {
            display:flex; flex-wrap:wrap; align-items:baseline; gap:var(--space-1) var(--space-2);
            color:var(--text-secondary); font-size:var(--text-sm);
        }
        .primary > span { flex-basis:100%; }
        .primary b { font-size:var(--text-2xl); font-weight:700; color:var(--text-primary); letter-spacing:-.03em; }
        .line, .example { display:flex; gap:var(--space-2); justify-content:space-between; align-items:baseline; }
        .line { padding-block-start:var(--space-2); border-top:1px solid var(--border-subtle); }
        .line[data-rate] { display:grid; grid-template-columns:minmax(0, 1fr) fit-content(65%); row-gap:var(--space-1); }
        .line [data-conversion] { grid-column:1 / -1; }
        .line b { text-align:end; }
        [data-alternative] {
            display:grid; gap:var(--space-2); padding:var(--space-3);
            border-radius:var(--radius-md); background:var(--glass-tint-subtle);
        }
        .line[data-route=free] b, .line[data-chat-default=free] b { color:var(--success); }
        .line[data-route=managed] b, .line[data-chat-default=managed] b { color:var(--accent); }
        .line small { display:block; font-size:var(--text-xs); color:var(--text-secondary); }
        .example {
            padding:var(--space-2) var(--space-3);
            border-radius:var(--radius-md); background:var(--accent-subtle); color:var(--accent);
        }
        .amount { white-space:nowrap; }
        footer { font-size:var(--text-xs); }
        @media (pointer:coarse), (hover:none) {
            button, :host([compact]) button { min-height:var(--control-min-tap-target); min-width:var(--control-min-tap-target); }
        }
        @media (forced-colors:active) { .badge { border-color:ButtonText; } }
    `];

    constructor() {
        super();
        this.action = '';
        this.capability = 'llm_chat';
        this.detailed = false;
        this.expanded = false;
        this.restricted = false;
        this.compact = false;
        this.draft = false;
        this.external = false;
        this.provider = '';
        this.model = '';
        this.withAttachments = false;
        this.textOnly = false;
    }

    private get participant(): boolean {
        const auth = this.session.value;
        const companyId = accountCompanyId(auth);
        return !this.restricted && auth.status === 'authenticated' && !!companyId && !!profileUserId(auth)
            && (this.companyId === undefined || companyId === this.companyId);
    }

    private get snapshot(): BillingQuotes | null {
        return this.participant ? companyQuotes(this.session.value, this.quotes.lastResult) : null;
    }

    private refresh(maxAge: number): void {
        if (!this.participant || this.quotes.busy) return;
        const age = Date.now() - this.quotes.state.receivedAt;
        if (age >= maxAge || age < 0 || (!this.snapshot && !this.quotes.error)) void this.quotes.run({});
    }

    override platformBusReady(): void {
        this.useDomEvent(this.narrow, 'change', () => this.requestUpdate());
        this.useDomEvent(window, 'focus', () => this.refresh(3000));
        this.useDomEvent(document, 'visibilitychange', () => {
            if (!document.hidden) this.refresh(3000);
            PlatformPriceChip.scheduleRefresh();
        });
        this.refresh(PRICE_REFRESH_MS);
    }

    override updated(): void {
        const layer = this.renderRoot.querySelector<PlatformPopover>('platform-popover');
        if (layer) layer.anchor = this.renderRoot.querySelector('button');
        if (this.participant && !this.quotes.lastRequestId) {
            queueMicrotask(() => { if (this.isConnected && !this.quotes.lastRequestId) this.refresh(0); });
        }
        if (this.isConnected && this.participant) PlatformPriceChip.readers.add(this);
        else PlatformPriceChip.readers.delete(this);
        PlatformPriceChip.scheduleRefresh();
    }

    override disconnectedCallback(): void {
        PlatformPriceChip.readers.delete(this);
        PlatformPriceChip.scheduleRefresh();
        super.disconnectedCallback();
    }

    private rateValue(rate: BillingRate): string {
        return rate.amount === null ? this.t(`price.state.${rate.state}`) : formatBillingRub(rate.amount, this.locale.value);
    }

    private renderLine(rate: BillingRate, primary: boolean): TemplateResult {
        const label = this.t(`price.name.${rate.key}`);
        const unit = this.t(`price.unit.${rate.key}`);
        if (!primary) {
            const conversion = rate.key === 'usd' && rate.amount !== null ? this.snapshot?.usd_conversion : null;
            return html`<div class="line" data-rate=${rate.key}>
                <span>${label}<small>${unit}</small></span>
                <b>${this.rateValue(rate)}</b>
                ${conversion ? html`<small data-conversion>${this.t('price.conversion',
                    conversionTerms(conversion, this.locale.value))}</small>` : nothing}
            </div>`;
        }
        return html`
            <div class="primary" data-primary=${rate.key}>
                ${rate.key !== this.action ? html`<span>${label}</span>` : nothing}
                <b>${this.rateValue(rate)}</b>${unit}
            </div>
            ${rate.example_quantity !== null && rate.example_total !== null ? html`
                <div class="example">
                    <span>${this.t(`price.example.${rate.key}`, { count: rate.example_quantity })}</span>
                    <b class="amount">${formatBillingRub(rate.example_total, this.locale.value)}</b>
                </div>` : nothing}`;
    }

    private offers(snapshot: BillingQuotes): BillingRate[] {
        const { action, draft, provider, model } = this;
        if (action === 'voice') {
            return groups.voice!.flatMap(kind => {
                const choice = this.voiceProviders?.[kind] ?? '';
                return typeof choice === 'string' ? speechRate(snapshot, kind, choice) ?? [] : [];
            });
        }
        const speech = action === 'stt' || action === 'tts' || action === 'vad';
        const retrievalDraft = draft && provider && (action === 'embedding' || action === 'rerank');
        if (speech || retrievalDraft || action === provider) {
            const rate = speech && !draft ? speechRate(snapshot, action, provider)
                : providerRate(snapshot, action, provider, model);
            return rate ? [rate] : [];
        }
        return snapshot.rates;
    }

    private renderModelStage(capability: string, route: ModelPaymentRoute): TemplateResult {
        return html`<div class="line" data-model-stage=${capability} data-route=${route}>
            <span>${this.t(`price.stage.${capability}`)}</span>
            <b>${this.t(`price.state.${route === 'byok' ? 'external' : route}`)}</b>
        </div>`;
    }

    override render(): TemplateResult {
        const snapshot = this.snapshot;
        const inherited = this.modelRoute === 'inherit';
        const route = inherited ? snapshot?.model_routes[this.capability] ?? 'unavailable' : this.modelRoute;
        const external = this.external || route === 'byok';
        const title = this.t(`price.name.${route === 'free' ? 'pool' : this.action}`);
        const stages = this.action === 'retrieval' && snapshot
            ? { ...snapshot.default_retrieval, ...this.retrieval } : undefined;
        const compareSearch = this.textOnly && !!stages;
        const tasks = this.action === 'analysis' && this.withAttachments
            ? ['llm_chat', 'llm_summarize', 'llm_vision'] : modelStages[this.action] ?? [];
        const models = snapshot ? tasks.map(task => ({
            task, route: snapshot.model_routes[task] ?? 'unavailable',
        })) : [];
        const metered = models.some(item => item.route === 'managed');
        const keys = stages ? groups.retrieval!.filter(key => key === 'embedding' ? stages.semantic : stages.rerank)
            : metered ? [...(groups[this.action] ?? []), ...modelKeys] : groups[this.action];
        const rows = snapshot && !external && route !== 'free' && route !== 'unavailable' && route !== 'choose'
            ? this.offers(snapshot) : [];
        const lines = keys ? keys.flatMap(k => rows.filter(r => r.key === k)) : rows.filter(r => r.key === this.action);
        const model = keys?.includes('input');
        const defaultChat = !this.modelRoute && !external && (this.action === 'employee' || this.action === 'execution' || (this.detailed && this.action === 'model'))
            ? snapshot?.model_routes.llm_chat : undefined;
        const variable = !!model || this.action === 'search';
        const billed = this.action === 'recording' ? lines.filter(line => line.key === 'recording') : lines;
        let mode: Mode;
        if (!this.participant) mode = 'restricted';
        else if (!snapshot) mode = this.quotes.error || this.quotes.lastResult ? 'unavailable' : 'loading';
        else if (compareSearch) mode = 'free';
        else if (this.action === 'voice' && lines.length !== keys?.length) mode = 'unavailable';
        else if (external) mode = 'external';
        else if (models.some(item => item.route === 'unavailable')
            || (metered && !lines.some(line => modelKeys.includes(line.key)))
            || (tasks.length && groups[this.action]?.some(key => !lines.some(line => line.key === key)))) mode = 'unavailable';
        else if (stages && (stages.semantic === undefined || stages.rerank === undefined || lines.length !== keys?.length)) mode = 'unavailable';
        else if (route === 'free' || (stages && !stages.semantic && lines.every(row => row.state === 'disabled'))) mode = 'free';
        else if (models.length && !metered && !billed.some(row => row.state === 'paid' || row.state === 'unavailable')) {
            mode = models.some(item => item.route === 'byok') || billed.some(row => row.state === 'external') ? 'external' : 'free';
        } else mode = priceMode(billed, variable);
        const labelMode = mode === 'restricted' && !this.restricted ? 'unavailable' : mode;
        const state = this.t(`price.state.${labelMode === 'variable' && route === 'managed' ? 'managed' : labelMode}`);
        const lead = lines[0];
        const detailedRate = this.detailed && !variable && lead?.amount != null && mode === 'paid'
            ? lead : null;
        const badge = detailedRate ? this.rateValue(detailedRate) : state;
        const unit = detailedRate ? this.t(`price.unit.${detailedRate.key}`) : '';
        const topic = compareSearch ? 'text_only' : stages?.semantic === false ? 'lexical'
            : groups.search?.some(key => key === this.action) ? 'search' : this.action;
        const help = labelMode === 'unavailable' || labelMode === 'loading' || labelMode === 'restricted'
            ? labelMode : mode === 'external' && !models.length && this.action !== 'voice' ? 'external' : route === 'free' ? 'pool' : topic;
        return html`
            <button type="button" part="trigger" aria-expanded=${String(this.expanded)} aria-controls="price"
                aria-label=${[this.t('price.details'), title, badge, unit].filter(Boolean).join(' · ')}
                aria-describedby=${this.expanded ? 'price' : nothing} data-mode=${mode}
                @click=${(event: Event) => {
                    event.stopPropagation();
                    this.renderRoot.querySelector<PlatformPopover>('platform-popover')?.show();
                }}>
                ${this.detailed ? html`<span class="label">${title}
                    ${unit ? html`<small>${unit}</small>` : nothing}</span>` : nothing}
                <span class="badge" part="badge">
                    <span class="price-sign" aria-hidden="true">
                        <platform-icon name="tag" size=${this.compact ? '16' : '14'}></platform-icon>
                        ${mode === 'free' ? html`<span class="price-check">
                            <platform-icon name="check" size="11"></platform-icon>
                        </span>` : nothing}
                    </span>
                    <span class="badge-label">${badge}</span>
                </span>
            </button>
            <platform-popover id="price" trigger="hover" role="tooltip" placement=${this.detailed ? 'bottom-end' : this.narrow.matches ? 'bottom-start' : 'right-start'}
                @popover-open=${() => { this.expanded = true; this.refresh(3000); }}
                @popover-close=${() => { this.expanded = false; }}>
                <article aria-live="polite">
                    <header><strong>${title}</strong>
                        ${snapshot ? html`<span class="payer"><platform-icon name="building-one" size="14"></platform-icon>
                            ${this.t('price.payer', { company: snapshot.company_name, plan: this.t(`tariff_plans.${snapshot.plan}.name`) })}</span>` : nothing}
                    </header>
                    ${models.map(item => this.renderModelStage(item.task, item.route))}
                    ${defaultChat ? html`<div class="line" data-chat-default=${defaultChat}>
                        <span>${this.t('price.chat_default')}</span>
                        <b>${this.t(`price.state.${defaultChat === 'byok' ? 'external' : defaultChat}`)}</b>
                    </div>` : nothing}
                    ${compareSearch ? html`
                        <div class="line" data-route="free">
                            <span>${this.t('price.text_search')}</span><b>${state}</b>
                        </div>
                        ${lines.length ? html`<section data-alternative>
                            <b>${this.t('price.semantic_search')}</b>
                            ${lines.map(rate => this.renderLine(rate, false))}
                        </section>` : nothing}`
                        : lines.map((rate, index) => this.renderLine(rate, !variable && this.action !== 'voice' && index === 0))}
                    ${snapshot && this.action === 'sandbox' ? html`<span>${this.t('price.remaining',
                        { count: Math.floor(snapshot.sandbox_remaining_ms / 1000) })}</span>` : nothing}
                    ${(models.length || this.action === 'voice') && (models.some(item => item.route === 'byok') || billed.some(row => row.state === 'external'))
                        ? html`<span>${this.t('price.help.external')}</span>` : nothing}
                    ${inherited && snapshot ? html`<span>${this.t('price.help.inherited')}</span>` : nothing}
                    <footer><platform-icon name="info" size="14"></platform-icon><span>${this.t(`price.help.${help}`)}</span></footer>
                </article>
            </platform-popover>`;
    }
}

customElements.define('platform-price-chip', PlatformPriceChip);
