import { css, html, nothing, type PropertyDeclarations, type PropertyValues, type TemplateResult } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformElement } from '../../platform-element/index.js';
import { isPlainRecord } from '../../events/payload.js';
import type { ControllerFor } from '../../base/use-resource.js';
import type { Condition, ContextEstimate, ContextRule, ContextSample, LLMCallConfig, LLMContextPatch, SummaryPatch } from '../../events/wire/flows.gen.js';
import { progressStyles, renderMeter } from '../progress.js';
import { contextMark } from './context-mark.js';
import '../platform-price-chip.js';
import { chatModelOptions, describeModel, modelOptionBadge, selectedPaymentRoute } from './model-registry.js';
import '../fields/platform-field.js';
import '../platform-segmented-control.js';
import '../glass-button.js';

const METRICS: Condition['metric'][] = [
    'input_percent', 'input_tokens', 'remaining_tokens', 'messages', 'turns',
    'tool_percent', 'tool_tokens', 'tool_calls', 'largest_result',
];
const ACTIONS: ContextRule['action'][] = ['trim_results', 'hide_results', 'drop_completed_groups', 'summarize'];
type Changed = CustomEvent<{ value: unknown }>;
type Option = {
    value: string; label: string; disabledReason?: string | undefined; badge?: ReturnType<typeof modelOptionBadge>;
};

function numeric(e: Changed, min: number, max: number): number | undefined {
    e.stopPropagation();
    const raw = e.detail.value;
    if (raw === null || raw === undefined || raw === '') return undefined;
    const value = Number(raw);
    return Number.isFinite(value) ? Math.min(max, Math.max(min, Math.trunc(value))) : undefined;
}

export class LlmCompactionEditor extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties: PropertyDeclarations = {
        config: { attribute: false }, resolved: { attribute: false }, models: { attribute: false },
        sampleModel: { attribute: false }, locked: { type: Boolean }, company: { type: Boolean },
        _sample: { state: true }, _result: { state: true }, _pending: { state: true },
        _expanded: { state: true }, _editing: { state: true }, _details: { state: true },
    };
    declare config: LLMContextPatch;
    declare resolved: LLMContextPatch;
    declare sampleModel?: LLMCallConfig;
    declare models: unknown[];
    declare locked: boolean;
    declare company: boolean;
    declare private _expanded: boolean;
    declare private _sample: Pick<ContextSample, 'scenario' | 'window' | 'summary_window' | 'input_cap' | 'output_cap'> | null;
    declare private _result: { signature: string; estimate: ContextEstimate | null } | null;
    declare private _pending: boolean;
    private _calculator?: ControllerFor<'flows/llm_context_estimate'>;
    declare private _editing: string;
    declare private _details: boolean;

    constructor() {
        super();
        this.config = {};
        this.resolved = {};
        this.models = [];
        this.locked = false;
        this.company = false;
        this._expanded = false;
        this._sample = null;
        this._result = null;
        this._pending = false;
        this._editing = '';
        this._details = false;
    }

    static override styles = [PlatformElement.styles, progressStyles, css`
        :host { display: block; min-width: 0; container-type: inline-size; }
        .panel {
            border: 1px solid var(--glass-border-subtle); border-radius: var(--radius-lg);
            padding: var(--space-3);
            background: linear-gradient(125deg, color-mix(in srgb, var(--accent) 6%, transparent), transparent 60%);
        }
        .panel, .body, .rule { display: grid; gap: var(--space-3); min-width: 0; }
        .row, .actions, .head { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
        .context-mark { width: 28px; color: var(--accent); --context-paper: var(--glass-solid-medium); }
        .head { justify-content: space-between; }
        .documents { padding-block-start: var(--space-3); border-block-start: 1px solid var(--glass-border-subtle); }
        .row { flex-wrap: nowrap; }
        .copy { flex: 1; min-width: 0; overflow-wrap: anywhere; }
        h4, h5 { margin: 0; font-size: var(--text-sm); font-weight: var(--font-semibold); color: var(--text-primary); }
        p { margin: 0; font-size: var(--text-xs); color: var(--text-secondary); line-height: var(--leading-normal); }
        .number {
            display: grid; place-items: center; flex-shrink: 0; width: var(--space-6); height: var(--space-6);
            background: color-mix(in srgb, var(--accent) 12%, transparent); color: var(--accent);
            border-radius: var(--radius-full); font-size: var(--text-xs); font-variant-numeric: tabular-nums;
        }
        .grid { display: grid; gap: var(--space-2); grid-template-columns: repeat(auto-fit,minmax(min(100%, 12rem),1fr)); }
        .rule { padding-block-start: var(--space-3); border-block-start: 1px solid var(--glass-border-subtle); }
        .budget {
            display: grid; gap: var(--space-2); padding: var(--space-3);
            border-radius: var(--radius-md); background: color-mix(in srgb, var(--accent) 6%, transparent);
            font-variant-numeric: tabular-nums;
        }
        .sample { display: grid; gap: var(--space-3); min-width: 0; }
        .report { display: grid; gap: var(--space-2); padding: var(--space-3);
            border-radius: var(--radius-md); background: var(--glass-bg-subtle); }
        .report strong { font-size: var(--text-lg); font-variant-numeric: tabular-nums; }
        .figures { display: grid; gap: var(--space-1) var(--space-3);
            grid-template-columns: repeat(auto-fit, minmax(min(100%, 10rem), 1fr)); }
        .figures p { display: flex; justify-content: space-between; gap: var(--space-2); }
        .figures b { color: var(--text-primary); font-variant-numeric: tabular-nums; }
        .warning { color: var(--text-primary); border-inline-start: 2px solid var(--accent); padding-inline-start: var(--space-2); }
        .budget strong { color: var(--text-primary); font-weight: var(--font-semibold); }
        .budget .head { gap: var(--space-1); }
        .muted { color: var(--text-tertiary); }
        .condition { display: grid; align-items: end; gap: var(--space-2); grid-template-columns: minmax(0, 2fr) minmax(5rem, 1fr) auto; }
        .group { display: grid; gap: var(--space-2); padding-inline-start: var(--space-3); border-inline-start: 2px solid var(--glass-border-subtle); }
        .condition, platform-field, platform-segmented-control { min-width: 0; }
        @container (max-width: 27rem) {
            .condition { grid-template-columns: minmax(0,1fr) auto; }
            .condition platform-field:first-child { grid-column: 1 / -1; }
            .row { flex-wrap: wrap; }
        }
    `];

    private label(key: string) { return this.t(`compaction.${key}`); }
    private get rules() { return this.config.rules ?? this.resolved.rules ?? []; }
    private origin(field: string) {
        const origins = this.resolved.origins;
        const source = isPlainRecord(origins) ? origins[field] : null;
        return this.label(source === 'company' || source === 'flow' || source === 'resource'
            ? 'from_' + source : 'from_profile');
    }
    private setField(key: string, value: unknown) {
        const next = { ...this.config };
        if (value === undefined || value === '') delete next[key];
        else next[key] = value;
        this.emit('change', { config: next });
    }
    private setSummary(key: string, value: unknown) {
        const next = { ...this.config.summary };
        if (value === undefined || value === '') delete next[key];
        else next[key] = value;
        this.setField('summary', Object.keys(next).length ? next : undefined);
    }
    private setRule(rule: ContextRule) {
        this.setField('rules', this.rules.map(item => item.id === rule.id ? rule : item));
    }
    private addRule() {
        const id = crypto.randomUUID();
        this._editing = id;
        this.setField('rules', [...this.rules, {
            id, enabled: true, action: 'summarize', when: [[{ metric: 'input_percent', value: 80 }]],
            target_percent: 65, keep_waves: 1,
        }]);
    }
    private move(index: number, delta: number) {
        const next = [...this.rules];
        const [item] = next.splice(index, 1);
        if (!item) return;
        next.splice(index + delta, 0, item);
        this.setField('rules', next);
    }
    private button(key: string, click: () => void, disabled = false) {
        return html`<glass-button type="button" size="sm" variant="ghost" ?disabled=${disabled}
            @click=${click}>${this.label(key)}</glass-button>`;
    }
    private choices(keys: string[]) {
        return { values: keys.map(value => ({ value, label: this.label(value) })) };
    }
    private get budget() {
        const scope = this.resolved.budget;
        if (!scope || typeof scope === 'string' || !scope.max_input_tokens) return null;
        const reserved = (scope.output_reserve_tokens ?? 0) + (scope.reasoning_reserve_tokens ?? 0)
            + (scope.safety_buffer_tokens ?? 0);
        return { total: scope.max_input_tokens, reserved, input: Math.max(0, scope.max_input_tokens - reserved) };
    }
    private format(value: number) {
        return value.toLocaleString(this.platformLocale);
    }
    private renderBudget() {
        const budget = this.budget;
        if (!budget) return nothing;
        const { total, reserved, input } = budget;
        return html`<div class="budget">
            <div class="head">
                <p>${this.label('input_room')} <strong>${this.format(input)}</strong> / ${this.format(total)}</p>
                <p>${this.label('reserved')} <strong>${this.format(reserved)}</strong></p>
            </div>
            ${renderMeter(this.label('input_room'), 100 * input / total, input ? undefined : 'error')}
            <p>${this.label(input ? 'budget_hint' : 'no_room')}</p>
        </div>`;
    }
    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (!changed.has('sampleModel') || !this._sample) return;
        const previous = changed.get('sampleModel');
        const keys = ['provider', 'model', 'context_length', 'input_token_limit', 'output_token_limit', 'max_tokens'] as const;
        if (keys.some(key => previous?.[key] !== this.sampleModel?.[key])) {
            this._sample = null;
            this._result = null;
        }
    }

    private example(): ContextSample {
        const { summary, mode, budget, retrieval } = this.resolved;
        const effective = { ...summary, ...this.config.summary };
        if (this.locked) effective.model = summary?.model ?? 'current';
        const disabled = this.config.mode === 'off' || (this.config.profile === 'off' && !this.config.mode);
        const compaction = disabled ? 'off' : this.config.compaction ?? this.resolved.compaction;
        const total = Math.min(16384, this.budget?.total ?? 16384);
        const model = this.sampleModel;
        const window = this._sample?.window ?? model?.context_length ?? total;
        return {
            scenario: this._sample?.scenario ?? 'tools', window,
            input_cap: this._sample ? this._sample.input_cap : model?.input_token_limit,
            output_cap: this._sample ? this._sample.output_cap : model?.output_token_limit,
            requested_output: this._sample?.scenario === 'document' ? model?.max_tokens : undefined,
            summary_window: this._sample?.summary_window ?? (effective.model && effective.model !== 'current' ? 4096 : window),
            policy: {
                budget, retrieval: this.config.retrieval ?? retrieval, compaction, rules: this.rules,
                mode: this.config.mode ?? (mode === 'off' && compaction !== 'off' ? 'window' : mode),
                summary: effective,
                document_strategy: this.config.document_strategy ?? this.resolved.document_strategy,
                document_max_calls: this.config.document_max_calls ?? this.resolved.document_max_calls,
            },
        };
    }

    private async calculate() {
        if (this._pending) return;
        const input = this.example();
        const { policy: _policy, ...params } = input;
        this._sample = params;
        this._pending = true;
        try {
            this._calculator ??= this.useOp('flows/llm_context_estimate');
            const estimate = await this._calculator.run(input);
            this._result = { signature: JSON.stringify(input), estimate };
        } finally {
            this._pending = false;
        }
    }

    private report(result: ContextEstimate) {
        const { before, after, input_limit: limit } = result;
        const isDocument = this._sample?.scenario === 'document';
        const issue = result.issue && (isDocument ? this.label(result.issue === 'calls'
            ? 'document_calls_limit' : result.issue === 'output' ? 'document_output_conflict' : 'document_no_fit') : this.label('issue_' + result.issue));
        const steps = (result.applied ?? []).flatMap(id => {
            const rule = this.rules.find(r => r.id === id);
            return rule ? [this.label(rule.action)] : [];
        });
        const figures = (keys: (keyof ContextEstimate & string)[]) => html`<div class="figures">
            ${keys.map(key => {
                const value = result[key];
                const label = isDocument && (key === 'calls' || key === 'history')
                    ? 'document_' + key : 'sample_' + key;
                return typeof value === 'number' && value > 0
                    ? html`<p>${this.label(label)} <b>${this.format(value)}</b></p>` : nothing;
            })}
        </div>`;
        return html`<div class="report" role="status">
            <div class="head">
                <strong>${this.format(before)} → ${after == null ? this.label('no_fit') : this.format(after)}</strong>
                <p>${this.label('input_room')} ${this.format(limit)}</p>
            </div>
            ${renderMeter(this.label('sample_load'), Math.min(100, (after ?? before) * 100 / Math.max(1, limit)),
                after == null ? 'error' : 'success')}
            ${issue ? html`<p class="warning">${issue}</p>`
                : html`<p>${isDocument ? this.label('document_report') : steps.join(' → ') || this.label('sample_unchanged')}</p>`}
            ${figures(['summarized', 'retained', 'omitted', 'tool_changes', 'calls', 'packet', 'output_limit'])}
            <h5>${this.label('sample_initial')}</h5>
            ${figures(['instructions', 'history', 'tools', 'schemas'])}
            ${result.memory || result.rag ? html`<h5>${this.label('sample_sources')}</h5>
                ${figures(['memory', 'rag'])}` : nothing}
        </div>`;
    }

    private renderSample() {
        const sample = this._sample;
        const value = this._result?.signature === JSON.stringify(this.example()) ? this._result.estimate : undefined;
        const field = (key: 'window' | 'summary_window' | 'input_cap' | 'output_cap') => sample ? html`
            <platform-field type="integer" mode="edit" .label=${this.label('sample_' + key)} .value=${sample[key]}
                @change=${(e: Changed) => {
                    const cap = key === 'input_cap' || key === 'output_cap';
                    this._sample = { ...(this._sample ?? sample), [key]: numeric(e, cap ? 1 : 512, 2000000) ?? (cap ? null : sample[key]) };
                }}></platform-field>` : nothing;
        return html`<div class="sample" aria-busy=${this._pending}>
            <div class="head">
                ${this.button(this._pending ? 'calculating' : sample ? 'recalculate' : 'try',
                    () => { void this.calculate(); }, this._pending)}
                ${sample ? this.button('close_sample', () => { this._sample = null; this._result = null; }) : nothing}
            </div>
            ${sample ? html`
                <p>${this.label(sample.scenario === 'document' ? 'document_sample_hint' : 'sample_hint')}</p>
                <div class="grid">
                    <platform-field type="enum" mode="edit" .label=${this.label('sample_type')}
                        .config=${this.choices(['chat', 'tools', 'file', 'document'])} .value=${sample.scenario}
                        @change=${(e: Changed) => {
                            e.stopPropagation();
                            const scenario = e.detail.value;
                            if (scenario === 'chat' || scenario === 'tools' || scenario === 'file' || scenario === 'document') {
                                this._sample = { ...sample, scenario };
                            }
                        }}></platform-field>
                    ${field('window')}${sample.scenario === 'document' ? html`${field('input_cap')}${field('output_cap')}` : field('summary_window')}
                </div>
                ${this._pending ? nothing : value === undefined ? html`<p>${this.label('recheck')}</p>`
                    : value ? this.report(value) : html`<p class="warning" role="alert">${this.label('sample_invalid')}</p>`}
            ` : nothing}
        </div>`;
    }

    private metricText(item: Condition) {
        const ratio = item.metric.endsWith('_percent');
        const budget = this.budget;
        const threshold = ratio && budget?.input
            ? ` (≈ ${this.format(Math.ceil(budget.input * item.value / 100))})` : '';
        return `${this.label(item.metric)} ${item.metric === 'remaining_tokens' ? '≤' : '≥'} ${this.format(item.value)}${ratio ? '%' : ''}${threshold}`;
    }
    private renderConditions(rule: ContextRule) {
        const update = (index: number, group: Condition[]) => {
            const when = rule.when.map((prev, i) => i === index ? group : prev).filter(items => items.length);
            if (when.length) this.setRule({ ...rule, when });
        };
        return html`${rule.when.map((group, i) => {
            const available = METRICS.filter(metric => !group.some(x => x.metric === metric));
            const metric = available[0];
            return html`
                ${i ? html`<h5>${this.label('or')}</h5>` : nothing}
                <div class="group">
                    ${group.map((item, j) => html`
                        <div class="condition">
                            <platform-field type="enum" mode="edit" .label=${this.label(j ? 'and' : 'when')}
                                .value=${item.metric} .config=${this.choices([item.metric, ...available])}
                                @change=${(e: Changed) => {
                                    e.stopPropagation();
                                    const next = available.find(m => m === e.detail.value);
                                    if (next) update(i, group.map(c => c === item ? { metric: next, value: next.endsWith('_percent') ? 80 : 1 } : c));
                                }}></platform-field>
                            <platform-field type="integer" mode="edit" .value=${item.value}
                                .label=${this.label(item.metric === 'remaining_tokens' ? 'at_most' : 'at_least')}
                                @change=${(e: Changed) => {
                                    const value = numeric(e, 1, item.metric.endsWith('_percent') ? 100 : 10000000);
                                    if (value !== undefined) update(i, group.map(c => c === item ? { ...c, value } : c));
                                }}></platform-field>
                            ${this.button('remove', () => update(i, group.filter(c => c !== item)), group.length === 1 && rule.when.length === 1)}
                        </div>`)}
                    <div class="actions">
                        ${metric ? this.button('add_and', () => update(i, [...group, { metric, value: 1 }])) : nothing}
                    </div>
                </div>`;
        })}
        <div class="actions">${this.button('add_or', () => this.setRule({
            ...rule, when: [...rule.when, [{ metric: 'input_percent', value: 80 }]],
        }), rule.when.length >= 8)}</div>`;
    }
    private renderRule(rule: ContextRule, index: number) {
        const editing = this._editing === rule.id;
        const enabled = rule.enabled !== false;
        const duplicate = this.rules.slice(0, index).some(previous => previous.enabled !== false
            && previous.action === rule.action && JSON.stringify(previous.when) === JSON.stringify(rule.when));
        const input = this.budget?.input;
        const unreachable = input != null && rule.when.some(group => group.some(item =>
            ['input_tokens', 'tool_tokens', 'largest_result'].includes(item.metric) && item.value > input));
        return html`<div class="rule">
            <div class="row">
                <span class="number">${index + 1}</span>
                <div class="copy">
                    <h5 class=${enabled ? '' : 'muted'}>${this.label(rule.action)} ${enabled ? '' : this.label('off')}</h5>
                    <p>${rule.when.map(group => group.map(item => this.metricText(item)).join(` ${this.label('and')} `)).join(` ${this.label('or')} `)}</p>
                </div>
                ${this.button(editing ? 'done' : 'edit', () => { this._editing = editing ? '' : rule.id; })}
            </div>
            ${enabled && duplicate ? html`<p class="warning">${this.label('same_rule')}</p>` : nothing}
            ${enabled && unreachable ? html`<p class="warning">${this.label('over_limit')}</p>` : nothing}
            ${editing ? html`
                <div class="grid">
                    <platform-field type="boolean" mode="edit" .label=${this.label('enabled')} .value=${enabled}
                        @change=${(e: Changed) => { e.stopPropagation(); this.setRule({ ...rule, enabled: e.detail.value === true }); }}></platform-field>
                    <platform-field type="enum" mode="edit" .label=${this.label('action')} .value=${rule.action}
                        .config=${this.choices(ACTIONS)} @change=${(e: Changed) => {
                            e.stopPropagation();
                            const action = ACTIONS.find(value => value === e.detail.value);
                            if (action) this.setRule({ ...rule, action });
                        }}></platform-field>
                    <platform-field type="integer" mode="edit" .label=${this.label('target')} .value=${rule.target_percent}
                        @change=${(e: Changed) => this.setRule({ ...rule, target_percent: numeric(e, 1, 99) ?? rule.target_percent })}></platform-field>
                    ${rule.action === 'summarize' ? nothing : html`
                        <platform-field type="integer" mode="edit" .value=${rule.keep_waves} .label=${this.label('keep_waves')}
                            @change=${(e: Changed) => this.setRule({ ...rule, keep_waves: numeric(e, 0, 1000) ?? rule.keep_waves })}></platform-field>
                        <platform-field type="string" mode="edit" .label=${this.label('exclude')} .value=${rule.exclude_tools?.join(', ')}
                            @change=${(e: Changed) => {
                                e.stopPropagation();
                                const names = typeof e.detail.value === 'string' ? e.detail.value.split(',').map(s => s.trim()).filter(Boolean) : [];
                                this.setRule({ ...rule, exclude_tools: names });
                            }}></platform-field>`}
                </div>
                ${this.renderConditions(rule)}
                <div class="actions">
                    ${this.button('up', () => this.move(index, -1), index === 0)}
                    ${this.button('down', () => this.move(index, 1), index + 1 === this.rules.length)}
                    ${this.button('delete', () => this.setField('rules', this.rules.filter(item => item.id !== rule.id)))}
                </div>` : nothing}
        </div>`;
    }


    private modelPicker(summary: SummaryPatch, parent: SummaryPatch, choices: ReturnType<typeof chatModelOptions>) {
        const name = (model: SummaryPatch['model']) => typeof model === 'object' && model
            ? `${model.provider} · ${model.model}` : this.label(model ?? 'current');
        if (this.locked) return html`<p role="status">${this.label('locked')} · ${name(parent.model)}</p>`;
        const encode = (model: SummaryPatch['model']) => typeof model === 'object' && model
            ? JSON.stringify([model.provider, model.model]) : model ?? '';
        const options: Option[] = [
            { value: '', label: `${this.origin('model')} · ${name(parent.model)}` },
            { value: 'current', label: this.label('current') },
            { value: 'company', label: this.label('company') },
        ];
        for (const option of choices) {
            if (!option.selection) continue;
            const { label, disabledReason } = describeModel(option.selection, option, this.platformLocale);
            options.push({
                value: encode({ ...option.selection }), label: `${option.providerLabel} · ${label}`, disabledReason,
                badge: modelOptionBadge(option.selection.provider, this.platformLocale),
            });
        }
        const value = encode(summary.model);
        if (!options.some(option => option.value === value)) {
            options.push({ value, label: name(summary.model), disabledReason: this.label('unavailable') });
        }
        return html`<platform-field type="enum" mode="edit" .label=${this.label('model')}
            .hint=${this.label('model_hint')} .value=${value} .config=${{ values: options }}
            @change=${(e: Changed) => {
                e.stopPropagation();
                const value = e.detail.value;
                if (value === 'current' || value === 'company' || !value) {
                    this.setSummary('model', value);
                    return;
                }
                const option = choices.find(item => item.selection && encode({ ...item.selection }) === value);
                if (option?.selection && !option.unavailableReason) this.setSummary('model', option.selection);
            }}></platform-field>`;
    }

    private documentSettings() {
        const strategy = this.config.document_strategy ?? this.resolved.document_strategy ?? 'auto';
        const options = ['inherit', 'auto', 'whole'].map(value => ({
            value, label: this.label(value === 'auto' ? 'document_auto' : value),
        }));
        return html`<section class="documents body">
            <div class="head"><h5>${this.label('documents')}</h5>
                <p>${this.config.document_strategy ? this.label('custom_hint') : this.origin('document_strategy')}</p>
            </div>
            <platform-segmented-control density="compact" .items=${options}
                aria-label=${this.label('documents')} .value=${this.config.document_strategy ?? 'inherit'}
                @change=${(e: Changed) => {
                    e.stopPropagation();
                    const next = e.detail.value;
                    this.setField('document_strategy', next === 'inherit' ? undefined : next);
                }}></platform-segmented-control>
            <p>${this.label(strategy === 'auto' ? 'document_auto_hint' : 'document_whole_hint')}</p>
            ${strategy === 'auto' ? html`<platform-field type="integer" mode="edit"
                .label=${this.label('document_max_calls')} .value=${this.config.document_max_calls ?? null}
                .placeholder=${String(this.resolved.document_max_calls ?? this.label('document_auto_calls'))}
                .hint=${this.config.document_max_calls != null ? this.label('custom_hint')
                    : this.resolved.document_max_calls == null ? this.label('document_auto_calls_hint') : this.origin('document_max_calls')}
                @change=${(e: Changed) => this.setField('document_max_calls', numeric(e, 1, 128))}
            ></platform-field>` : nothing}
        </section>`;
    }

    private summarySettings() {
        const parent = this.resolved.summary ?? {};
        const draft = this.config.summary ?? {};
        const choices = chatModelOptions({ items: this.models });
        const selection = this.locked ? parent.model : draft.model ?? parent.model;
        const route = selection && typeof selection === 'object'
            ? selectedPaymentRoute(choices, selection)
            : selection === 'company' ? 'inherit' : undefined;
        const number = (key: string, min: number, max: number) => html`
            <platform-field type="integer" mode="edit" .label=${this.label(key)}
                .value=${draft[key] ?? null} .placeholder=${String(parent[key] ?? this.label('automatic'))}
                .hint=${draft[key] == null ? this.origin(key) : this.label('custom_hint')}
                @change=${(e: Changed) => this.setSummary(key, numeric(e, min, max))}></platform-field>`;
        return html`
            <div class="rule">
                <div class="head">
                    <h5>${this.label('summary')}
                        <platform-price-chip action="model" capability="llm_summarize" .modelRoute=${route}></platform-price-chip>
                    </h5>
                    ${this.config.summary ? html`<p>${this.label('custom_hint')}</p>` : nothing}
                </div>
                ${this.modelPicker(draft, parent, choices)}
                <div class="grid">
                    ${number('keep_last_messages', 0, 10000)}
                    ${number('max_output_tokens', 32, 32768)}
                </div>
                <p>${this.label('tail_hint')}</p>
                ${this.company ? html`<platform-field type="boolean" mode="edit" .label=${this.label('lock')}
                    .value=${this.config.lock_summary_model === true} @change=${(e: Changed) => {
                        e.stopPropagation();
                        this.setField('lock_summary_model', e.detail.value === true ? true : undefined);
                    }}></platform-field>` : nothing}
                <platform-field type="text" mode="edit" .label=${this.label('prompt')}
                    .hint=${[this.label('prompt_hint'), draft.prompt ? this.label('custom_hint') : this.origin('prompt')].join(' ')}
                    .value=${draft.prompt ?? ''}
                    .placeholder=${parent.prompt || this.label('standard_prompt')}
                    @change=${(e: Changed) => { e.stopPropagation(); this.setSummary('prompt', e.detail.value); }}></platform-field>
                <div class="actions">
                    ${this.button(this._details ? 'collapse' : 'limits', () => { this._details = !this._details; })}
                    ${this.config.summary ? this.button('reset_summary', () => this.setField('summary', undefined)) : nothing}
                </div>
                ${this._details ? html`<div class="grid">
                    ${number('chunk_tokens', 64, 1000000)}
                    ${number('max_chars', 128, 128000)}
                    ${number('max_calls', 1, 128)}
                    ${number('timeout_seconds', 1, 300)}
                </div><p>${this.label('limits_hint')}</p>` : nothing}
            </div>`;
    }

    override render(): TemplateResult {
        const blocked = this.config.mode === 'off' || (this.config.profile === 'off' && !this.config.mode);
        const effective = blocked ? 'off' : this.config.compaction ?? this.resolved.compaction ?? 'off';
        const enabled = this.rules.filter(item => item.enabled !== false);
        const summary = enabled.some(item => item.action === 'summarize');
        const items = ['inherit', 'auto', 'force', 'off'].map(value => ({ value, label: this.label(value) }));
        return html`<section class="panel">
            <div class="head">
                <div class="copy">
                    <div class="row">${contextMark}<h4>${this.label('title')}</h4></div>
                    <p role="status">${this.label(effective)}${!this.config.compaction && !blocked
                        ? html` · ${this.origin('compaction')}` : nothing} · ${this.label(effective === 'off' ? 'off_hint' : summary ? 'summary_hint' : 'tools_hint')}</p>
                </div>
                ${this.button(this._expanded ? 'collapse' : 'configure', () => { this._expanded = !this._expanded; })}
            </div>
            <platform-segmented-control density="compact" .items=${items} .value=${this.config.compaction ?? 'inherit'}
                aria-label=${this.label('title')}
                @change=${(e: Changed) => {
                    e.stopPropagation();
                    const next = e.detail.value;
                    this.setField('compaction', next === 'inherit' ? undefined : next);
                    if (next === 'auto' || next === 'force') this._expanded = true;
                }}></platform-segmented-control>
            ${blocked ? html`<p role="status">${this.label('profile_off')}</p>` : nothing}
            ${this._expanded ? html`<div class="body">
                ${this.renderBudget()}
                ${this.renderSample()}
                <p>${this.label(effective === 'force' ? 'force_hint' : 'order_hint')}</p>
                <div class="head"><h5>${this.label('rules_title')}</h5>
                    <p>${this.config.rules ? this.label('custom_hint') : this.origin('rules')}</p>
                </div>
                ${repeat(this.rules, rule => rule.id, (rule, i) => this.renderRule(rule, i))}
                <div class="actions">
                    ${this.button('add', () => this.addRule(), this.rules.length >= 16)}
                    ${this.config.rules ? this.button('reset_rules', () => this.setField('rules', undefined)) : nothing}
                </div>
                ${summary || this.company ? this.summarySettings() : nothing}
                ${this.documentSettings()}
            </div>` : nothing}
        </section>`;
    }
}

customElements.define('platform-llm-compaction-editor', LlmCompactionEditor);
