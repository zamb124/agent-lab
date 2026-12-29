import { css, html, nothing, type PropertyDeclarations, type TemplateResult } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformElement } from '../../platform-element/index.js';
import type { Condition, ContextRule, LLMContextPatch, SummaryPatch } from '../../events/wire/frontend.gen.js';
import { progressStyles, renderMeter } from '../progress.js';
import { chatModelOptions, describeModel } from './model-registry.js';
import '../fields/platform-field.js';
import '../platform-segmented-control.js';
import '../glass-button.js';

const METRICS: Condition['metric'][] = [
    'input_percent', 'input_tokens', 'remaining_tokens', 'messages', 'turns',
    'tool_percent', 'tool_tokens', 'tool_calls', 'largest_result',
];
const ACTIONS: ContextRule['action'][] = ['trim_results', 'hide_results', 'drop_completed_groups', 'summarize'];
type Changed = CustomEvent<{ value: unknown }>;
type Option = { value: string; label: string; disabledReason?: string | undefined };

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
        locked: { type: Boolean }, company: { type: Boolean },
        _expanded: { state: true }, _editing: { state: true }, _details: { state: true },
    };
    declare config: LLMContextPatch;
    declare resolved: LLMContextPatch;
    declare models: unknown[];
    declare locked: boolean;
    declare company: boolean;
    declare private _expanded: boolean;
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
        .head { justify-content: space-between; }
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
        return html`<div class="rule">
            <div class="row">
                <span class="number">${index + 1}</span>
                <div class="copy">
                    <h5 class=${enabled ? '' : 'muted'}>${this.label(rule.action)} ${enabled ? '' : this.label('off')}</h5>
                    <p>${rule.when.map(group => group.map(item => this.metricText(item)).join(` ${this.label('and')} `)).join(` ${this.label('or')} `)}</p>
                </div>
                ${this.button(editing ? 'done' : 'edit', () => { this._editing = editing ? '' : rule.id; })}
            </div>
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


    private modelPicker(summary: SummaryPatch, parent: SummaryPatch) {
        const name = (model: SummaryPatch['model']) => typeof model === 'object' && model
            ? `${model.provider} · ${model.model}` : this.label(model ?? 'current');
        if (this.locked) return html`<p role="status">${this.label('locked')} · ${name(parent.model)}</p>`;
        const encode = (model: SummaryPatch['model']) => typeof model === 'object' && model
            ? JSON.stringify([model.provider, model.model]) : model ?? '';
        const options: Option[] = [
            { value: '', label: `${this.label('inherit')} · ${name(parent.model)}` },
            { value: 'current', label: this.label('current') },
            { value: 'company', label: this.label('company') },
        ];
        const choices = chatModelOptions({ items: this.models });
        for (const option of choices) {
            if (!option.selection) continue;
            const { label, disabledReason } = describeModel(option.selection, option, this.platformLocale);
            options.push({
                value: encode({ ...option.selection }), label: `${option.providerLabel} · ${label}`, disabledReason,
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

    private summarySettings() {
        const parent = this.resolved.summary ?? {};
        const draft = this.config.summary ?? {};
        const number = (key: string, min: number, max: number) => html`
            <platform-field type="integer" mode="edit" .label=${this.label(key)}
                .value=${draft[key] ?? null} .placeholder=${String(parent[key] ?? this.label('automatic'))}
                @change=${(e: Changed) => this.setSummary(key, numeric(e, min, max))}></platform-field>`;
        return html`
            <div class="rule">
                <h5>${this.label('summary')}</h5>
                ${this.modelPicker(draft, parent)}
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
                    .hint=${this.label('prompt_hint')} .value=${draft.prompt ?? ''}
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
                    <h4>${this.label('title')}</h4>
                    <p role="status">${this.label(effective)} · ${this.label(effective === 'off' ? 'off_hint' : summary ? 'summary_hint' : 'tools_hint')}</p>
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
                <p>${this.label(effective === 'force' ? 'force_hint' : 'order_hint')}</p>
                ${repeat(this.rules, rule => rule.id, (rule, i) => this.renderRule(rule, i))}
                <div class="actions">
                    ${this.button('add', () => this.addRule(), this.rules.length >= 16)}
                    ${this.config.rules ? this.button('reset_rules', () => this.setField('rules', undefined)) : nothing}
                </div>
                ${summary || this.company ? this.summarySettings() : nothing}
            </div>` : nothing}
        </section>`;
    }
}

customElements.define('platform-llm-compaction-editor', LlmCompactionEditor);
