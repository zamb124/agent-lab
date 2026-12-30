/**
 * networkle-reflect-ask — «Спросить пространство»: reflect с цитатами-ссылками.
 *
 * Универсальный компонент для любого namespace: досье клиента в пространстве
 * продаж и рефлексия банка памяти — один код. Цитаты кликабельны в entity-detail
 * (evidence-навигация); layers_used и confidence показываются честно, пустое
 * evidence — явное «недостаточно данных», не выдуманный ответ.
 */

import { recordRoute } from '../_helpers/entity-type-ids.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-price-chip.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/fields/platform-field.js';
import { surfaceActionStyles } from '@platform/lib/styles/shared/button.styles.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import type { NamespacesReflectResponse } from '@platform/lib/events/wire/networkle.gen.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    PropertyValues,
    TemplateResult,
} from 'lit';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';

const LAYER_LABEL_KEYS: Record<string, string> = {
    mental_models: 'reflect_ask.layer_mental_models',
    observations: 'reflect_ask.layer_observations',
    facts: 'reflect_ask.layer_facts',
    other: 'reflect_ask.layer_other',
};

export class NetworkleReflectAsk extends PlatformElement {
    static i18nNamespace = 'networkle';
    declare namespace: string;

    static override styles: CSSResultGroup = [PlatformElement.styles, surfaceActionStyles, css`
        :host {
            display: block;
            width: 100%;
            min-width: 0;
            box-sizing: border-box;
        }
        .ask-shell {
            border: 1px solid var(--border-default);
            border-radius: var(--radius-lg);
            background: var(--bg-secondary);
            padding: var(--space-3);
            display: flex;
            flex-direction: column;
            gap: var(--space-2);
        }
        .ask-header {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            color: var(--text-secondary);
            font-size: var(--text-sm);
            font-weight: 600;
        }
        .ask-form {
            display: flex;
            gap: var(--space-2);
            align-items: center;
        }
        platform-field { flex: 1; min-width: 0; }
        platform-button { flex: none; }
        .ask-thinking {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            color: var(--text-secondary);
            font-size: var(--text-sm);
            padding: var(--space-2) 0;
        }
        .ask-answer {
            color: var(--text-primary);
            font-size: var(--text-sm);
            line-height: 1.55;
            white-space: pre-wrap;
            word-break: break-word;
        }
        .ask-meta {
            display: flex;
            flex-wrap: wrap;
            gap: var(--space-1);
            align-items: center;
        }
        .ask-layer {
            font-size: var(--text-xs);
            color: var(--text-secondary);
            border: 1px solid var(--border-default);
            border-radius: var(--radius-full);
            padding: 1px var(--space-2);
        }
        .ask-confidence {
            font-size: var(--text-xs);
            color: var(--text-secondary);
        }
        .ask-insufficient {
            display: flex;
            align-items: center;
            gap: var(--space-1);
            font-size: var(--text-xs);
            color: var(--warning);
            font-weight: 600;
        }
        .ask-citations {
            display: flex;
            flex-direction: column;
            gap: var(--space-1);
            border-top: 1px solid var(--border-default);
            padding-top: var(--space-2);
        }
        .ask-citation {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            min-width: 0;
            min-height: var(--control-height);
            border: 1px solid transparent;
            background: transparent;
            padding: var(--space-1) var(--space-2);
            border-radius: var(--radius-md);
            cursor: pointer;
            text-align: start;
            font: inherit;
            transition: var(--motion-transition-colors);
        }
        @media (max-width: 767px) {
            .ask-citation {
                flex-direction: column;
                align-items: stretch;
                gap: var(--space-1);
            }
            .ask-citation .ask-citation-name { max-width: 100%; }
            .ask-citation .ask-citation-quote { flex: auto; }
        }
        .ask-citation-name {
            flex-shrink: 0;
            font-size: var(--text-sm);
            font-weight: 600;
            color: var(--accent);
            max-width: 40%;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .ask-citation-quote {
            flex: 1;
            min-width: 0;
            font-size: var(--text-xs);
            color: var(--text-secondary);
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .ask-error {
            color: var(--error);
            font-size: var(--text-sm);
        }
    `];

    static override properties: PropertyDeclarations = {
        namespace: { type: String, attribute: 'namespace' },
    };

    private readonly _reflectOp: ControllerFor<'networkle/namespaces_reflect'> = this.useOp('networkle/namespaces_reflect');
    private _question = '';
    private _pending: Promise<NamespacesReflectResponse | null> | null = null;
    private _result: NamespacesReflectResponse | null = null;
    private _failed = false;

    constructor() {
        super();
        this.namespace = '';
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useEvent(CoreEvents.AUTH_COMPANY_SWITCHED, () => this._reset());
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('namespace')) this._reset();
    }

    private _reset() {
        this._question = '';
        this._pending = null;
        this._result = null;
        this._failed = false;
        this.requestUpdate();
    }

    private async _onSubmit() {
        const query = this._question.trim();
        const namespace = this.namespace.trim();
        if (!query || !namespace || this._pending) return;
        this._failed = false;
        this._result = null;
        const request = this._reflectOp.run({ namespace, query, budget: 'standard', max_tokens: 4096 });
        this._pending = request;
        this.requestUpdate();
        const result = await request;
        if (this._pending !== request) return;
        this._pending = null;
        if (result && result.namespace === namespace) this._result = result;
        else this._failed = true;
        this.requestUpdate();
    }

    private _onCitation(entityId: string, entityType: string) {
        if (entityId.length === 0) return;
        this.navigate(recordRoute(entityType), { itemId: entityId });
    }

    private _renderResult(): TemplateResult | typeof nothing {
        if (this._pending) {
            return html`<div class="ask-thinking" role="status">${this.t('reflect_ask.thinking')}</div>`;
        }
        if (this._failed) {
            return html`<div class="ask-error" role="alert">${this.t('reflect_ask.error')}</div>`;
        }
        if (!this._result) return nothing;
        const result = this._result;
        const citations = result.citations ?? [];
        return html`
            ${result.insufficient_evidence
                ? html`
                    <div class="ask-insufficient">
                        <platform-icon name="alert-triangle" size="12"></platform-icon>
                        ${this.t('reflect_ask.insufficient')}
                    </div>
                `
                : nothing}
            <div class="ask-answer" role="status">${result.answer}</div>
            <div class="ask-meta">
                ${result.layers_used?.map(
                    (layer) => html`
                        <span class="ask-layer">${this.t(LAYER_LABEL_KEYS[layer] ?? 'reflect_ask.layer_other')}</span>
                    `
                )}
                ${typeof result.confidence === 'number' ? html`<span class="ask-confidence">
                    ${this.t('reflect_ask.confidence')}: ${Math.round(result.confidence * 100)}%
                </span>` : nothing}
                ${typeof result.retrieved_count === 'number' ? html`<span class="ask-confidence">
                    ${this.t('reflect_ask.retrieved')}: ${result.retrieved_count}
                </span>` : nothing}
            </div>
            ${citations.length > 0
                ? html`
                    <div class="ask-citations">
                        ${citations.map(
                            (citation) => html`
                                <button
                                    type="button"
                                    class="surface-action ask-citation"
                                    title=${citation.quote}
                                    @click=${() => this._onCitation(citation.entity_id, citation.entity_type)}
                                >
                                    <span class="ask-citation-name">${citation.entity_name}</span>
                                    <span class="ask-citation-quote">${citation.quote}</span>
                                </button>
                            `
                        )}
                    </div>
                `
                : nothing}
        `;
    }

    override render(): TemplateResult {
        const busy = this._pending !== null;
        return html`
            <div class="ask-shell">
                <div class="ask-header">
                    <platform-icon name="sparkles" size="14"></platform-icon>
                    ${this.t('reflect_ask.title')}
                    <platform-price-chip action="reflect"></platform-price-chip>
                </div>
                <div class="ask-form">
                    <platform-field type="string" mode="edit"
                        aria-label=${this.t('reflect_ask.title')}
                        .value=${this._question}
                        placeholder=${this.t('reflect_ask.placeholder')}
                        ?disabled=${busy}
                        @change=${(event: CustomEvent<{ value: string }>) => {
                            this._question = event.detail.value;
                            this._failed = false;
                            this._result = null;
                            this.requestUpdate();
                        }}
                        @keydown=${(event: KeyboardEvent) => {
                            if (event.key !== 'Enter' || event.isComposing || event.repeat) return;
                            event.preventDefault();
                            void this._onSubmit();
                        }}
                    ></platform-field>
                    <platform-button variant="primary" icon="search" aria-label=${this.t('reflect_ask.submit')}
                        .loading=${busy} ?disabled=${!this._question.trim() || !this.namespace.trim()}
                        @click=${this._onSubmit}
                    ></platform-button>
                </div>
                ${this._renderResult()}
            </div>
        `;
    }
}

if (!customElements.get('networkle-reflect-ask')) {
    customElements.define('networkle-reflect-ask', NetworkleReflectAsk);
}
