/**
 * ShopModifiersModal — редактор групп модификаторов товара.
 *
 * Поток:
 *   1. `modifier_groups_list` грузит библиотеку групп магазина (с product_ids).
 *   2. Прикреплённые к товару группы — сверху, библиотека — ниже с «Прикрепить».
 *   3. Группа раскрывается: настройки (режим, лимиты, цена) + опции
 *      (имя, цена, default, доступность, удалить) + inline-добавление.
 *   4. «AI-предложить» — `ai_suggest_options` по названию блюда, найденные
 *      опции создаются в группе одним проходом.
 */

import { html, css } from 'lit';
import type { PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';
import { buildShopProductFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-switch.js';
import '@platform/lib/components/fields/platform-field.js';

interface OptionRow {
    shop_modifier_option_id: string;
    name: string;
    price_minor: number;
    photo_file_id: string | null;
    nutrition_delta: { kcal?: number; protein_g?: number; fat_g?: number; carb_g?: number };
    is_default: boolean;
    is_available: boolean;
    max_per_option: number;
    nested_group_id: string | null;
}

interface GroupRow {
    shop_modifier_group_id: string;
    name: string;
    kind: string;
    selection_mode: string;
    min_selected: number;
    max_selected: number | null;
    price_mode: string;
    is_active: boolean;
    product_ids: string[];
    options: OptionRow[];
}

interface SuggestionItem {
    name: string;
    price_minor: number;
}

function _str(e: CustomEvent<{ value?: unknown }>): string {
    const v = e.detail.value;
    return typeof v === 'string' ? v : typeof v === 'number' ? String(v) : '';
}

export class ShopModifiersModal extends PlatformModal {
    static modalKind = 'shop.modifiers';
    static i18nNamespace = 'shop';

    declare shopId: string;
    declare productId: string;
    declare productName: string;
    declare nutritionEnabled: boolean;

    private _groupsOp: OpController;
    private _groupCreateOp: OpController;
    private _groupUpdateOp: OpController;
    private _groupRemoveOp: OpController;
    private _optionCreateOp: OpController;
    private _optionUpdateOp: OpController;
    private _optionRemoveOp: OpController;
    private _attachOp: OpController;
    private _detachOp: OpController;
    private _suggestOp: OpController;
    private _uploadOp: OpController;
    private _locale: SelectController<string>;

    declare _groups: GroupRow[];
    declare _openGroupId: string;
    declare _draftGroupName: string;
    declare _draftOptionName: string;
    declare _draftOptionPrice: string;
    declare _suggestBusyFor: string;

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        shopId: { type: String, attribute: 'shop-id' },
        productId: { type: String, attribute: 'product-id' },
        productName: { type: String, attribute: 'product-name' },
        nutritionEnabled: { type: Boolean, attribute: 'nutrition-enabled' },
        _groups: { state: true },
        _openGroupId: { state: true },
        _draftGroupName: { state: true },
        _draftOptionName: { state: true },
        _draftOptionPrice: { state: true },
        _suggestBusyFor: { state: true },
    };

    static override styles = [
        ...(PlatformModal.styles ? [PlatformModal.styles] : []),
        css`
            .body { display: flex; flex-direction: column; gap: var(--space-4); padding: var(--space-4); }
            .hint { font-size: var(--text-xs); color: var(--text-tertiary); line-height: 1.5; }
            .create-row { display: flex; gap: var(--space-2); align-items: end; }
            .create-row platform-field { flex: 1; }
            .group {
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                overflow: hidden;
            }
            .group.attached { border-color: color-mix(in srgb, var(--accent) 45%, transparent); }
            .group-head {
                display: flex; align-items: center; gap: var(--space-2);
                padding: var(--space-3);
                cursor: pointer;
            }
            .group-head:hover { background: color-mix(in srgb, var(--text-primary) 4%, transparent); }
            .group-head .name { flex: 1; font-weight: var(--font-semibold); color: var(--text-primary); font-size: var(--text-sm); }
            .badges { display: flex; gap: var(--space-1); flex-wrap: wrap; }
            .badge {
                font-size: var(--text-xs); padding: 2px 8px; border-radius: 999px;
                background: color-mix(in srgb, var(--text-primary) 8%, transparent);
                color: var(--text-secondary); white-space: nowrap;
            }
            .badge.req { background: color-mix(in srgb, var(--warning) 18%, transparent); color: var(--warning); }
            .badge.abs { background: color-mix(in srgb, var(--accent) 16%, transparent); color: var(--accent); }
            .group-body { border-top: 1px solid var(--glass-border-subtle); padding: var(--space-3); display: flex; flex-direction: column; gap: var(--space-3); }
            .settings { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: var(--space-2); align-items: end; }
            .opt-row {
                display: grid; grid-template-columns: 30px minmax(0, 2fr) 90px auto auto auto;
                gap: var(--space-2); align-items: center;
                padding: var(--space-1) 0;
                border-bottom: 1px solid var(--glass-border-subtle);
            }
            .opt-row:last-child { border-bottom: 0; }
            .opt-photo {
                width: 28px; height: 28px; border-radius: var(--radius-sm);
                border: 1px dashed var(--glass-border-subtle);
                background: color-mix(in srgb, var(--text-primary) 4%, transparent);
                cursor: pointer; overflow: hidden; padding: 0;
                display: flex; align-items: center; justify-content: center;
                color: var(--text-tertiary);
            }
            .opt-photo:hover { border-color: var(--accent); color: var(--accent); }
            .opt-photo img { width: 100%; height: 100%; object-fit: cover; }
            .opt-nutri {
                display: grid; grid-template-columns: repeat(4, 1fr);
                gap: var(--space-2); padding: 0 0 var(--space-1) 38px;
                border-bottom: 1px solid var(--glass-border-subtle);
            }
            .opt-add { display: grid; grid-template-columns: 2fr 90px auto; gap: var(--space-2); align-items: end; margin-top: var(--space-2); }
            .sec-title { font-size: var(--text-xs); font-weight: var(--font-semibold); color: var(--text-tertiary); text-transform: uppercase; letter-spacing: 0.04em; }
            .group-actions { display: flex; gap: var(--space-2); justify-content: flex-end; }
            .lib-note { font-size: var(--text-xs); color: var(--text-tertiary); }
        `,
    ];

    constructor() {
        super();
        this.size = 'lg';
        this._groups = [];
        this._openGroupId = '';
        this._draftGroupName = '';
        this._draftOptionName = '';
        this._draftOptionPrice = '';
        this._suggestBusyFor = '';
        this._groupsOp = this.useOp('shop/modifier_groups_list');
        this._groupCreateOp = this.useOp('shop/modifier_group_create');
        this._groupUpdateOp = this.useOp('shop/modifier_group_update');
        this._groupRemoveOp = this.useOp('shop/modifier_group_remove');
        this._optionCreateOp = this.useOp('shop/modifier_option_create');
        this._optionUpdateOp = this.useOp('shop/modifier_option_update');
        this._optionRemoveOp = this.useOp('shop/modifier_option_remove');
        this._attachOp = this.useOp('shop/product_modifier_attach');
        this._detachOp = this.useOp('shop/product_modifier_detach');
        this._suggestOp = this.useOp('shop/ai_suggest_options');
        this._uploadOp = this.useOp('platform/file_create');
        this._locale = this.select((state) => (state.i18n.locale === '' ? 'en' : state.i18n.locale));
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (typeof this.shopId !== 'string' || this.shopId.length === 0) {
            throw new Error('ShopModifiersModal: prop "shopId" required');
        }
        if (typeof this.productId !== 'string' || this.productId.length === 0) {
            throw new Error('ShopModifiersModal: prop "productId" required');
        }
        void this._reload();
    }

    private async _reload() {
        const result = await this._groupsOp.run({ shop_id: this.shopId });
        if (result !== null && typeof result === 'object' && 'groups' in (result as Record<string, unknown>)) {
            const groups = (result as { groups?: unknown }).groups;
            this._groups = Array.isArray(groups) ? (groups as GroupRow[]) : [];
        }
    }

    private _money(minor: number): string {
        return formatPlatformNumber(minor / 100, this._locale.value, { minimumFractionDigits: 0, maximumFractionDigits: 2 });
    }

    private _attached(g: GroupRow): boolean {
        return g.product_ids.includes(this.productId);
    }

    private async _createGroup() {
        const name = this._draftGroupName.trim();
        if (name === '') return;
        const result = await this._groupCreateOp.run({ shop_id: this.shopId, name });
        if (result !== null) {
            this._draftGroupName = '';
            const created = result as Record<string, unknown>;
            if (typeof created.shop_modifier_group_id === 'string') this._openGroupId = created.shop_modifier_group_id;
            await this._reload();
        }
    }

    private async _patchGroup(g: GroupRow, patch: Record<string, unknown>) {
        await this._groupUpdateOp.run({
            shop_id: this.shopId,
            shop_modifier_group_id: g.shop_modifier_group_id,
            ...patch,
        });
        await this._reload();
    }

    private async _removeGroup(g: GroupRow) {
        await this._groupRemoveOp.run({
            shop_id: this.shopId,
            shop_modifier_group_id: g.shop_modifier_group_id,
        });
        await this._reload();
    }

    private async _attach(g: GroupRow) {
        await this._attachOp.run({
            shop_id: this.shopId,
            product_id: this.productId,
            group_id: g.shop_modifier_group_id,
        });
        await this._reload();
    }

    private async _detach(g: GroupRow) {
        await this._detachOp.run({
            shop_id: this.shopId,
            product_id: this.productId,
            group_id: g.shop_modifier_group_id,
        });
        await this._reload();
    }

    private async _addOption(g: GroupRow) {
        const name = this._draftOptionName.trim();
        const price = Math.round(parseFloat(this._draftOptionPrice.replace(',', '.') || '0') * 100);
        if (name === '' || !Number.isFinite(price) || price < 0) return;
        const result = await this._optionCreateOp.run({
            shop_id: this.shopId,
            group_id: g.shop_modifier_group_id,
            name,
            price_minor: price,
        });
        if (result !== null) {
            this._draftOptionName = '';
            this._draftOptionPrice = '';
            await this._reload();
        }
    }

    private async _uploadOptionPhoto(o: OptionRow, e: Event) {
        const input = e.target as HTMLInputElement;
        const file = input.files && input.files[0];
        if (!file) return;
        const result = await this._uploadOp.run({
            file,
            spec: buildShopProductFileCreateSpecJson({ shopId: this.shopId }),
        });
        if (result !== null && typeof result === 'object' && 'file_id' in (result as Record<string, unknown>)) {
            const fileId = (result as { file_id?: unknown }).file_id;
            if (typeof fileId === 'string') await this._patchOption(o, { photo_file_id: fileId });
        }
        input.value = '';
    }

    private _patchNutritionDelta(o: OptionRow, field: 'kcal' | 'protein_g' | 'fat_g' | 'carb_g', raw: string) {
        const v = parseFloat(raw.replace(',', '.'));
        const delta = { ...o.nutrition_delta };
        if (raw.trim() === '' || !Number.isFinite(v)) {
            delete delta[field];
        } else {
            delta[field] = v;
        }
        void this._patchOption(o, { nutrition_delta: delta });
    }

    private _numStr(v: number | undefined): string {
        return v === undefined ? '' : String(v);
    }

    private async _patchOption(o: OptionRow, patch: Record<string, unknown>) {
        await this._optionUpdateOp.run({
            shop_id: this.shopId,
            shop_modifier_option_id: o.shop_modifier_option_id,
            ...patch,
        });
        await this._reload();
    }

    private async _removeOption(o: OptionRow) {
        await this._optionRemoveOp.run({
            shop_id: this.shopId,
            shop_modifier_option_id: o.shop_modifier_option_id,
        });
        await this._reload();
    }

    private async _suggest(g: GroupRow) {
        this._suggestBusyFor = g.shop_modifier_group_id;
        try {
            const result = await this._suggestOp.run({
                shop_id: this.shopId,
                product_name: this.productName,
                group_name: g.name,
            });
            if (result !== null && typeof result === 'object' && 'items' in (result as Record<string, unknown>)) {
                const items = (result as { items?: unknown }).items;
                if (Array.isArray(items)) {
                    for (const item of items as SuggestionItem[]) {
                        await this._optionCreateOp.run({
                            shop_id: this.shopId,
                            group_id: g.shop_modifier_group_id,
                            name: item.name,
                            price_minor: item.price_minor,
                        });
                    }
                }
            }
        } finally {
            this._suggestBusyFor = '';
            await this._reload();
        }
    }

    private _badges(g: GroupRow): TemplateResult {
        const parts: TemplateResult[] = [];
        if (g.min_selected > 0) parts.push(html`<span class="badge req">${this.t('modifiers.required')}</span>`);
        if (g.price_mode === 'absolute') parts.push(html`<span class="badge abs">${this.t('modifiers.variant')}</span>`);
        if (g.kind === 'remove') parts.push(html`<span class="badge">${this.t('modifiers.remove_kind')}</span>`);
        parts.push(html`<span class="badge">${g.selection_mode === 'single' ? this.t('modifiers.single') : this.t('modifiers.multi')}</span>`);
        if (g.max_selected !== null) parts.push(html`<span class="badge">≤ ${g.max_selected}</span>`);
        return html`${parts}`;
    }

    private _renderGroup(g: GroupRow): TemplateResult {
        const attached = this._attached(g);
        const open = this._openGroupId === g.shop_modifier_group_id;
        return html`
            <div class="group ${attached ? 'attached' : ''}">
                <div class="group-head" @click=${() => { this._openGroupId = open ? '' : g.shop_modifier_group_id; }}>
                    <platform-icon name=${open ? 'chevron-down' : 'chevron-right'} size="14"></platform-icon>
                    <span class="name">${g.name}</span>
                    <span class="badges">${this._badges(g)}</span>
                    ${attached
                        ? html`<platform-button density="compact" variant="ghost" @click=${(e: Event) => { e.stopPropagation(); void this._detach(g); }}>${this.t('modifiers.detach')}</platform-button>`
                        : html`<platform-button density="compact" variant="secondary" @click=${(e: Event) => { e.stopPropagation(); void this._attach(g); }}>${this.t('modifiers.attach')}</platform-button>`}
                </div>
                ${open ? this._renderGroupBody(g, attached) : ''}
            </div>`;
    }

    private _renderGroupBody(g: GroupRow, attached: boolean): TemplateResult {
        const priceLabel = g.price_mode === 'absolute' ? this.t('modifiers.price_abs') : this.t('modifiers.price_delta');
        return html`
            <div class="group-body">
                <div class="settings">
                    <platform-field
                        type="string"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.field_name')}
                        .value=${g.name}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const v = _str(e).trim();
                            if (v !== '') void this._patchGroup(g, { name: v });
                        }}
                    ></platform-field>
                    <platform-field
                        type="enum"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.field_selection')}
                        .value=${g.selection_mode}
                        .config=${{ values: [
                            { value: 'single', label: this.t('modifiers.single') },
                            { value: 'multi', label: this.t('modifiers.multi') },
                        ] }}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const v = _str(e);
                            if (v === 'single' || v === 'multi') void this._patchGroup(g, { selection_mode: v });
                        }}
                    ></platform-field>
                    <platform-field
                        type="number"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.field_min')}
                        .value=${String(g.min_selected)}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const v = parseInt(_str(e), 10);
                            if (Number.isFinite(v) && v >= 0) void this._patchGroup(g, { min_selected: v });
                        }}
                    ></platform-field>
                    <platform-field
                        type="number"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.field_max')}
                        .value=${g.max_selected === null ? '' : String(g.max_selected)}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const raw = _str(e).trim();
                            const v = parseInt(raw, 10);
                            void this._patchGroup(g, { max_selected: raw === '' || !Number.isFinite(v) ? null : v });
                        }}
                    ></platform-field>
                    <platform-field
                        type="enum"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.field_price_mode')}
                        .value=${g.price_mode}
                        .config=${{ values: [
                            { value: 'delta', label: this.t('modifiers.price_delta') },
                            { value: 'absolute', label: this.t('modifiers.price_abs') },
                        ] }}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const v = _str(e);
                            if (v === 'delta' || v === 'absolute') void this._patchGroup(g, { price_mode: v });
                        }}
                    ></platform-field>
                </div>
                <div class="sec-title">${this.t('modifiers.options_title')} · ${priceLabel}</div>
                ${g.options.map((o) => html`
                    <div class="opt-row">
                        <button class="opt-photo" title=${this.t('modifiers.option_photo')}
                            ?disabled=${this._uploadOp.busy}
                            @click=${() => this.renderRoot.querySelector<HTMLInputElement>(`#opt-file-${o.shop_modifier_option_id}`)?.click()}>
                            ${o.photo_file_id !== null
                                ? html`<img src="/shop/api/v1/files/download/${o.photo_file_id}?v=sm!sq" alt="">`
                                : html`<platform-icon name="image" size="14"></platform-icon>`}
                        </button>
                        <input id="opt-file-${o.shop_modifier_option_id}" type="file" accept="image/*" style="display:none"
                            @change=${(e: Event) => this._uploadOptionPhoto(o, e)}>
                        <platform-field
                            type="string"
                            mode="edit"
                            pill-density="compact"
                            .value=${o.name}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                const v = _str(e).trim();
                                if (v !== '') void this._patchOption(o, { name: v });
                            }}
                        ></platform-field>
                        <platform-field
                            type="number"
                            mode="edit"
                            pill-density="compact"
                            .value=${(o.price_minor / 100).toString()}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                const v = Math.round(parseFloat(_str(e).replace(',', '.')) * 100);
                                if (Number.isFinite(v) && v >= 0) void this._patchOption(o, { price_minor: v });
                            }}
                        ></platform-field>
                        <platform-switch
                            size="sm"
                            label=${this.t('modifiers.is_default')}
                            ?checked=${o.is_default}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => void this._patchOption(o, { is_default: Boolean(e.detail.value) })}
                        ></platform-switch>
                        <platform-switch
                            size="sm"
                            label=${this.t('modifiers.is_available')}
                            ?checked=${o.is_available}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => void this._patchOption(o, { is_available: Boolean(e.detail.value) })}
                        ></platform-switch>
                        <platform-button icon-only density="dense" variant="ghost-danger"
                            aria-label=${this.t('modifiers.option_remove')}
                            @click=${() => void this._removeOption(o)}>
                            <platform-icon name="trash" size="14"></platform-icon>
                        </platform-button>
                    </div>
                    ${this.nutritionEnabled ? html`
                        <div class="opt-nutri">
                            <platform-field type="number" mode="edit" pill-density="compact" label=${this.t('modifiers.delta_kcal')}
                                .value=${this._numStr(o.nutrition_delta.kcal)}
                                @change=${(e: CustomEvent<{ value?: unknown }>) => this._patchNutritionDelta(o, 'kcal', _str(e))}></platform-field>
                            <platform-field type="number" mode="edit" pill-density="compact" label=${this.t('modifiers.delta_protein')}
                                .value=${this._numStr(o.nutrition_delta.protein_g)}
                                @change=${(e: CustomEvent<{ value?: unknown }>) => this._patchNutritionDelta(o, 'protein_g', _str(e))}></platform-field>
                            <platform-field type="number" mode="edit" pill-density="compact" label=${this.t('modifiers.delta_fat')}
                                .value=${this._numStr(o.nutrition_delta.fat_g)}
                                @change=${(e: CustomEvent<{ value?: unknown }>) => this._patchNutritionDelta(o, 'fat_g', _str(e))}></platform-field>
                            <platform-field type="number" mode="edit" pill-density="compact" label=${this.t('modifiers.delta_carb')}
                                .value=${this._numStr(o.nutrition_delta.carb_g)}
                                @change=${(e: CustomEvent<{ value?: unknown }>) => this._patchNutritionDelta(o, 'carb_g', _str(e))}></platform-field>
                        </div>` : ''}`)}
                <div class="opt-add">
                    <platform-field
                        type="string"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.option_name')}
                        .value=${this._draftOptionName}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => { this._draftOptionName = _str(e); }}
                    ></platform-field>
                    <platform-field
                        type="number"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.option_price')}
                        .value=${this._draftOptionPrice}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => { this._draftOptionPrice = _str(e); }}
                    ></platform-field>
                    <platform-button density="compact" variant="secondary" ?loading=${this._optionCreateOp.busy} @click=${() => void this._addOption(g)}>
                        ${this.t('modifiers.option_add')}
                    </platform-button>
                </div>
                <div class="group-actions">
                    <platform-button density="compact" variant="accent" ?disabled=${this._suggestBusyFor !== ''} @click=${() => void this._suggest(g)}>
                        <platform-icon name="sparkle" size="14"></platform-icon>
                        ${this._suggestBusyFor === g.shop_modifier_group_id ? this.t('modifiers.ai_busy') : this.t('modifiers.ai_suggest')}
                    </platform-button>
                    <platform-button density="compact" variant="ghost-danger" @click=${() => void this._removeGroup(g)}>
                        <platform-icon name="trash" size="14"></platform-icon> ${this.t('modifiers.group_remove')}
                    </platform-button>
                </div>
                ${!attached ? html`<div class="lib-note">${this.t('modifiers.library_note')}</div>` : ''}
            </div>`;
    }

    override renderHeader() {
        return this.t('modifiers.header');
    }

    override renderBody() {
        const attached = this._groups.filter((g) => this._attached(g));
        const library = this._groups.filter((g) => !this._attached(g));
        return html`
            <div class="body">
                <div class="hint">${this.t('modifiers.hint')} ${this.productName}</div>
                <div class="create-row">
                    <platform-field
                        type="string"
                        mode="edit"
                        pill-density="compact"
                        label=${this.t('modifiers.new_group')}
                        .value=${this._draftGroupName}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => { this._draftGroupName = _str(e); }}
                    ></platform-field>
                    <platform-button density="compact" variant="secondary" ?loading=${this._groupCreateOp.busy} @click=${() => void this._createGroup()}>
                        ${this.t('modifiers.group_create')}
                    </platform-button>
                </div>
                ${this._groupsOp.busy && this._groups.length === 0
                    ? html`<div class="hint">${this.t('modifiers.loading')}</div>`
                    : html`
                        ${attached.length > 0 ? html`<div class="sec-title">${this.t('modifiers.attached_title')}</div>` : ''}
                        ${attached.map((g) => this._renderGroup(g))}
                        ${library.length > 0 ? html`<div class="sec-title">${this.t('modifiers.library_title')}</div>` : ''}
                        ${library.map((g) => this._renderGroup(g))}
                    `}
            </div>`;
    }
}

customElements.define('shop-modifiers-modal', ShopModifiersModal);
registerModalKind(ShopModifiersModal.modalKind, 'shop-modifiers-modal');
