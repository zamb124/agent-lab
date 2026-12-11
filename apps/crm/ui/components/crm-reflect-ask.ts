/**
 * crm-reflect-ask — «Спросить пространство»: reflect с цитатами-ссылками.
 *
 * Универсальный компонент для любого namespace: досье клиента в пространстве
 * продаж и рефлексия банка памяти — один код. Цитаты кликабельны в entity-detail
 * (evidence-навигация); layers_used и confidence показываются честно, пустое
 * evidence — явное «недостаточно данных», не выдуманный ответ.
 */

import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';

interface ReflectCitation {
    entity_id: string;
    entity_name: string;
    entity_type: string;
    quote: string;
}

interface ReflectResult {
    answer: string;
    citations: ReflectCitation[];
    confidence: number;
    insufficient_evidence: boolean;
    layers_used: string[];
    retrieved_count: number;
}

type AskPhase = 'idle' | 'thinking' | 'done' | 'error';

const LAYER_LABEL_KEYS: Record<string, string> = {
    mental_models: 'reflect_ask.layer_mental_models',
    observations: 'reflect_ask.layer_observations',
    facts: 'reflect_ask.layer_facts',
    other: 'reflect_ask.layer_other',
};

export class CRMReflectAsk extends PlatformElement {
    static i18nNamespace = 'crm';
    declare namespace: string;

    static override styles: CSSResultGroup = css`
        :host {
            display: block;
            width: 100%;
            min-width: 0;
            box-sizing: border-box;
        }
        .ask-shell {
            border: 1px solid var(--border);
            border-radius: var(--radius-lg, 12px);
            background: var(--surface-1, var(--bg-secondary));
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
        .ask-input {
            flex: 1;
            min-width: 0;
            border: 1px solid var(--border);
            border-radius: var(--radius-md, 8px);
            background: var(--surface-2, var(--bg-primary));
            color: var(--text-primary);
            padding: var(--space-2) var(--space-3);
            font-size: var(--text-sm);
            font-family: inherit;
        }
        .ask-input:focus {
            outline: none;
            border-color: var(--accent, #2563eb);
        }
        .ask-submit {
            flex-shrink: 0;
            border: none;
            border-radius: var(--radius-md, 8px);
            background: var(--accent, #2563eb);
            color: var(--on-accent, #fff);
            padding: var(--space-2) var(--space-3);
            font-size: var(--text-sm);
            font-weight: 600;
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            gap: var(--space-1);
        }
        .ask-submit:disabled {
            opacity: 0.55;
            cursor: default;
        }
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
            border: 1px solid var(--border);
            border-radius: 999px;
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
            color: var(--warning, #b45309);
            font-weight: 600;
        }
        .ask-citations {
            display: flex;
            flex-direction: column;
            gap: var(--space-1);
            border-top: 1px solid var(--border);
            padding-top: var(--space-2);
        }
        .ask-citation {
            display: flex;
            align-items: baseline;
            gap: var(--space-2);
            min-width: 0;
            border: none;
            background: none;
            padding: var(--space-1) var(--space-2);
            border-radius: var(--radius-md, 8px);
            cursor: pointer;
            text-align: left;
            font-family: inherit;
        }
        .ask-citation:hover {
            background: var(--surface-2, var(--bg-primary));
        }
        .ask-citation-name {
            flex-shrink: 0;
            font-size: var(--text-sm);
            font-weight: 600;
            color: var(--accent, #2563eb);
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
            color: var(--danger, #dc2626);
            font-size: var(--text-sm);
        }
    `;

    static override properties: PropertyDeclarations = {
        namespace: { type: String, attribute: 'namespace' },
    };

    private _reflectOp: OpController;
    private _question: string;
    private _phase: AskPhase;
    private _result: ReflectResult | null;

    constructor() {
        super();
        this.namespace = '';
        this._reflectOp = this.useOp('crm/namespaces_reflect');
        this._question = '';
        this._phase = 'idle';
        this._result = null;
    }

    private async _onSubmit() {
        const query = this._question.trim();
        if (query.length === 0 || this.namespace.trim().length === 0 || this._phase === 'thinking') {
            return;
        }
        this._phase = 'thinking';
        this._result = null;
        this.requestUpdate();
        try {
            const raw = await this._reflectOp.run({
                namespace: this.namespace,
                query,
                budget: 'standard',
                max_tokens: 4096,
            });
            if (!isPlainRecord(raw)) {
                throw new Error('crm-reflect-ask: reflect response must be an object');
            }
            const citationsRaw = Array.isArray(raw.citations) ? raw.citations : [];
            const citations: ReflectCitation[] = [];
            for (const item of citationsRaw) {
                if (!isPlainRecord(item)) continue;
                if (typeof item.entity_id !== 'string' || item.entity_id.length === 0) continue;
                citations.push({
                    entity_id: item.entity_id,
                    entity_name: typeof item.entity_name === 'string' ? item.entity_name : item.entity_id,
                    entity_type: typeof item.entity_type === 'string' ? item.entity_type : '',
                    quote: typeof item.quote === 'string' ? item.quote : '',
                });
            }
            this._result = {
                answer: typeof raw.answer === 'string' ? raw.answer : '',
                citations,
                confidence: typeof raw.confidence === 'number' ? raw.confidence : 0,
                insufficient_evidence: raw.insufficient_evidence === true,
                layers_used: Array.isArray(raw.layers_used)
                    ? raw.layers_used.filter((x): x is string => typeof x === 'string')
                    : [],
                retrieved_count: typeof raw.retrieved_count === 'number' ? raw.retrieved_count : 0,
            };
            this._phase = 'done';
        } catch {
            this._phase = 'error';
            this._result = null;
        }
        this.requestUpdate();
    }

    private _onCitation(entityId: string) {
        if (entityId.length === 0) return;
        this.navigate('entity', { itemId: entityId });
    }

    private _renderResult(): TemplateResult | typeof nothing {
        if (this._phase === 'thinking') {
            return html`
                <div class="ask-thinking">
                    <platform-spinner size="sm"></platform-spinner>
                    ${this.t('reflect_ask.thinking')}
                </div>
            `;
        }
        if (this._phase === 'error') {
            return html`<div class="ask-error">${this.t('reflect_ask.error')}</div>`;
        }
        if (this._phase !== 'done' || this._result === null) {
            return nothing;
        }
        const result = this._result;
        return html`
            ${result.insufficient_evidence
                ? html`
                    <div class="ask-insufficient">
                        <platform-icon name="alert-triangle" size="12"></platform-icon>
                        ${this.t('reflect_ask.insufficient')}
                    </div>
                `
                : nothing}
            <div class="ask-answer">${result.answer}</div>
            <div class="ask-meta">
                ${result.layers_used.map(
                    (layer) => html`
                        <span class="ask-layer">${this.t(LAYER_LABEL_KEYS[layer] ?? 'reflect_ask.layer_other')}</span>
                    `
                )}
                <span class="ask-confidence">
                    ${this.t('reflect_ask.confidence')}: ${Math.round(result.confidence * 100)}%
                    · ${this.t('reflect_ask.retrieved')}: ${result.retrieved_count}
                </span>
            </div>
            ${result.citations.length > 0
                ? html`
                    <div class="ask-citations">
                        ${result.citations.map(
                            (citation) => html`
                                <button
                                    type="button"
                                    class="ask-citation"
                                    title=${citation.quote}
                                    @click=${() => this._onCitation(citation.entity_id)}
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
        const disabled = this._phase === 'thinking' || this.namespace.trim().length === 0;
        return html`
            <div class="ask-shell">
                <div class="ask-header">
                    <platform-icon name="sparkles" size="14"></platform-icon>
                    ${this.t('reflect_ask.title')}
                </div>
                <div class="ask-form">
                    <input
                        class="ask-input"
                        type="text"
                        data-canon="composer"
                        aria-label=${this.t('reflect_ask.placeholder')}
                        .value=${this._question}
                        placeholder=${this.t('reflect_ask.placeholder')}
                        ?disabled=${this._phase === 'thinking'}
                        @input=${(event: InputEvent) => {
                            this._question = (event.target as HTMLInputElement).value;
                        }}
                        @keydown=${(event: KeyboardEvent) => {
                            if (event.key === 'Enter') void this._onSubmit();
                        }}
                    />
                    <button
                        type="button"
                        class="ask-submit"
                        ?disabled=${disabled}
                        @click=${() => void this._onSubmit()}
                    >
                        <platform-icon name="search" size="14"></platform-icon>
                        ${this.t('reflect_ask.submit')}
                    </button>
                </div>
                ${this._renderResult()}
            </div>
        `;
    }
}

if (!customElements.get('crm-reflect-ask')) {
    customElements.define('crm-reflect-ask', CRMReflectAsk);
}
