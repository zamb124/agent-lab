/**
 * Универсальная модалка создания записи справочника склада.
 *
 * Страница передаёт через openModal props:
 *   modalTitle   — заголовок (уже локализованный);
 *   fields       — StockEntityFormField[] (label локализован, зависимые списки следуют за выбором в форме);
 *   submitOp     — имя async-op фабрики создания;
 *   buildPayload — (draft) => payload для op.run.
 *
 * Модалка сама ведёт draft, валидирует required и закрывается
 * по SUCCEEDED своего опа (страница на том же событии делает reload).
 */

import { html } from 'lit';
import type { PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { FactoryNameOfKind } from '@platform/lib/events/factory-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import { InstantFields } from '@platform/lib/components/fields/platform-field-date.js';

type Draft = Record<string, unknown>;

type FieldOption = { value: string; label: string };

export interface StockEntityFormField {
    key: string;
    label: string;
    type?: 'string' | 'number' | 'boolean' | 'enum' | 'datetime' | undefined;
    required?: boolean | undefined;
    options?: FieldOption[] | undefined;
    optionsFrom?: {
        key: string;
        load: (value: string) => Promise<FieldOption[] | null>;
    } | undefined;
}

export class StockEntityFormModal extends PlatformFormModal {
    private readonly times = new InstantFields(this);
    static modalKind = 'stock.entity_form';
    static i18nNamespace = 'stock';

    static override properties: PropertyDeclarations = {
        modalTitle: { attribute: false },
        fields: { attribute: false },
        submitOp: { attribute: false },
        buildPayload: { attribute: false },
        initialDraft: { attribute: false },
        _draft: { state: true },
    };
    declare modalTitle: string;
    declare fields: StockEntityFormField[];
    declare submitOp: FactoryNameOfKind<'async-op'>;
    declare buildPayload: (draft: Draft) => Record<string, unknown>;
    declare initialDraft: Draft;
    declare private _draft: Draft;

    private _op: OpController | null = null;
    private readonly _failed = new Set<string>();
    private readonly _pending = new Map<string, Promise<FieldOption[] | null>>();

    constructor() {
        super();
        this.size = 'md';
        this.modalTitle = '';
        this.fields = [];
        this.buildPayload = (d) => d;
        this.initialDraft = {};
        this._draft = {};
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._op = this.useOp(this.submitOp);
        this.useEvent(this._op.op.events.SUCCEEDED, () => { this.closeAfterSave(); });
        this._draft = { ...this.initialDraft };
        for (const field of this.fields) void this._loadOptions(field);
    }

    private async _loadOptions(field: StockEntityFormField) {
        const source = field.optionsFrom;
        if (!source) return;
        const value = this._draft[source.key];
        this._failed.delete(field.key);
        this._pending.delete(field.key);
        const update = (options?: FieldOption[]) => {
            this.fields = this.fields.map(f => f.key === field.key ? { ...f, options } : f);
        };
        update();
        if (typeof value !== 'string' || value === '') return;
        const request = source.load(value);
        this._pending.set(field.key, request);
        const result = await request;
        if (this._pending.get(field.key) !== request) return;
        this._pending.delete(field.key);
        if (result === null) this._failed.add(field.key);
        update(result ?? []);
    }

    private _change(key: string, value: unknown) {
        if (this._draft[key] === value) return;
        this._draft = { ...this._draft, [key]: value };
        for (const field of this.fields) {
            if (field.optionsFrom?.key !== key) continue;
            delete this._draft[field.key];
            void this._loadOptions(field);
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.isDirty = this.fields.some((f) => {
            const v = this._draft[f.key];
            return v !== undefined && v !== '' && v !== false;
        });
    }

    private get _valid(): boolean {
        if (this.times.invalid) return false;
        return this.fields.every((f) => {
            if (f.required !== true) return true;
            const v = this._draft[f.key];
            if (f.optionsFrom) return f.options?.some(o => o.value === v) === true;
            return typeof v === 'string' ? v.trim() !== '' : v !== undefined && v !== '';
        });
    }

    override async handleSubmit(): Promise<void> {
        if (this._op === null || !this._valid) return;
        await this._op.run(this.buildPayload(this._draft));
    }

    override renderHeader(): string {
        return this.modalTitle;
    }

    protected override footerSubmit() {
        return {
            label: this.t('settings.save'),
            disabled: !this._valid || this._op === null,
            busy: this._op?.busy === true,
        };
    }

    override renderBody(): TemplateResult {
        return html`
            <form class="form-grid" compact @submit=${this._onSubmit}>
                ${this.fields.map((f) => html`
                    <platform-field
                        type=${f.type ?? 'string'} mode="edit" @instant-validity=${this.times.onValidity}
                        .label=${f.label}
                        .value=${this._draft[f.key] ?? (f.type === 'boolean' ? false : '')}
                        ?required=${f.required === true}
                        ?disabled=${!!f.optionsFrom && !f.options?.length}
                        .placeholder=${this._pending.has(f.key) ? this.t('settings.loading') : ''}
                        .config=${f.optionsFrom || f.options ? { values: f.options ?? [] } : {}}
                        data-field=${f.key}
                        @change=${(e: CustomEvent) => this._change(f.key, e.detail.value)}
                    ></platform-field>
                    ${this._failed.has(f.key) ? html`
                        <platform-button variant="secondary" @click=${() => this._loadOptions(f)}>
                            ${this.t('settings.retry_options', { field: f.label })}
                        </platform-button>
                    ` : ''}
                `)}
            </form>
        `;
    }
}

customElements.define('stock-entity-form-modal', StockEntityFormModal);
registerModalKind(StockEntityFormModal.modalKind, 'stock-entity-form-modal');
