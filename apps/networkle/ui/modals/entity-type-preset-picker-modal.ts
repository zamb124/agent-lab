/**
 * Каталог типов сущностей из шаблонов пространств: карточки (lead, project, …)
 * для копирования определения в новый тип (при выборе подставляется type_id из шаблона, его можно изменить).
 */

import { cardFrame } from '@platform/lib/styles/shared/glass.styles.js';
import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { categoryStrip, filterGroupStyles, renderFilterTag } from '@platform/lib/components/filter-tag.js';
import { html, css } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import { NETWORKLE_ENTITY_TYPE_PRESET_PICKER_APPLIED } from '../_helpers/entity-type-create-events.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    PropertyValues,
} from 'lit';
import type {
    ResourceController,
} from '@platform/lib/base/use-resource.js';

const FILTER_ALL = '__all__';

const KIND_FILTER_ALL = '__kind_all__';
const KIND_NOTE = 'note';
const KIND_TASK = 'task';
const KIND_ENTITY = 'entity';

const NOTE_FAMILY_TYPE_IDS = new Set(['note', 'meeting', 'call']);
const TASK_ROOT_TYPE_ID = 'task';

function presetTemplateId(row: Record<string, unknown>): string {
    const id = row.template_id;
    if (typeof id !== 'string' || id.length === 0) {
        throw new Error('NetworkleEntityTypePresetPickerModal: template_id must be a non-empty string');
    }
    return id;
}

function _presetRowKind(typeObj: unknown): string {
    if (!isPlainRecord(typeObj) || typeof typeObj.type_id !== 'string' || typeObj.type_id.length === 0) {
        throw new Error('NetworkleEntityTypePresetPickerModal: type snapshot must include type_id');
    }
    const id = typeObj.type_id;
    if (NOTE_FAMILY_TYPE_IDS.has(id)) {
        return KIND_NOTE;
    }
    if (id === TASK_ROOT_TYPE_ID) {
        return KIND_TASK;
    }
    return KIND_ENTITY;
}

function _pickBetterPresetRow(a: Record<string, unknown>, b: Record<string, unknown>): Record<string, unknown> {
    const rank = (row: Record<string, unknown>) => (presetTemplateId(row) === 'sales' ? 0 : 1);
    const da = rank(a);
    const db = rank(b);
    if (da !== db) {
        return da < db ? a : b;
    }
    const idA = presetTemplateId(a);
    const idB = presetTemplateId(b);
    if (idA < idB) {
        return a;
    }
    if (idA > idB) {
        return b;
    }
    return a;
}

function presetTypeId(row: Record<string, unknown>): string | null {
    const typeObj = row.type;
    if (!isPlainRecord(typeObj)) return null;
    const typeId = typeObj.type_id;
    if (typeof typeId !== 'string' || typeId.length === 0) return null;
    return typeId;
}

function _dedupePresetRowsByTypeId(rows: unknown): Record<string, unknown>[] {
    if (!Array.isArray(rows)) {
        throw new Error('NetworkleEntityTypePresetPickerModal: preset rows must be an array');
    }
    const list: Record<string, unknown>[] = [];
    for (const row of rows) {
        if (!isPlainRecord(row)) {
            throw new Error('NetworkleEntityTypePresetPickerModal: preset row must be an object');
        }
        list.push(row);
    }
    const bestByType = new Map<string, Record<string, unknown>>();
    for (const row of list) {
        const id = presetTypeId(row);
        if (id === null) continue;
        const prev = bestByType.get(id);
        if (prev === undefined) {
            bestByType.set(id, row);
        } else {
            bestByType.set(id, _pickBetterPresetRow(prev, row));
        }
    }
    const firstIdx = new Map<string, number>();
    for (let i = 0; i < list.length; i++) {
        const row = list[i];
        if (row === undefined) {
            throw new Error('NetworkleEntityTypePresetPickerModal: preset row missing');
        }
        const id = presetTypeId(row);
        if (id === null || firstIdx.has(id)) continue;
        firstIdx.set(id, i);
    }
    const pairs = [...bestByType.entries()].sort((left, right) => {
        const ix = firstIdx.get(left[0]);
        const iy = firstIdx.get(right[0]);
        if (ix === undefined || iy === undefined) {
            throw new Error('NetworkleEntityTypePresetPickerModal: preset row index missing');
        }
        return ix - iy;
    });
    return pairs.map(([, row]) => row);
}

function _iconNameForPresetType(typeObj: unknown): string {
    if (!isPlainRecord(typeObj)) return 'layers';
    if (typeof typeObj.icon === 'string' && typeObj.icon.trim().length > 0) {
        return typeObj.icon.trim();
    }
    const id = typeof typeObj.type_id === 'string' ? typeObj.type_id : '';
    if (NOTE_FAMILY_TYPE_IDS.has(id)) {
        return 'doc-detail';
    }
    if (id === TASK_ROOT_TYPE_ID) {
        return 'checklist';
    }
    return 'layers';
}

export class NetworkleEntityTypePresetPickerModal extends PlatformModal {
    static modalKind = 'networkle.entity_type_preset_picker';
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        _filterTemplateId: { state: true },
        _kindFilter: { state: true },
        _selectedKey: { state: true },
    };
    declare _filterTemplateId: unknown;
    declare _kindFilter: unknown;
    declare _selectedKey: unknown;

    static override styles: CSSResultGroup = [
        ...(PlatformModal.styles ? [PlatformModal.styles] : []),
        filterGroupStyles,
        css`
            :host {
                --modal-width: min(960px, calc(100vw - 24px));
            }
            p.intro {
                color: var(--text-secondary);
                font-size: var(--text-sm);
                margin: 0 0 var(--space-4) 0;
                line-height: 1.45;
                flex-shrink: 0;
            }
            .content-area {
                container: presets / inline-size;
                height: min(70vh, 600px);
                overflow: hidden;
                box-sizing: border-box;
                display: flex;
                flex-direction: column;
                min-height: 0;
            }
            .shell {
                display: flex;
                gap: var(--space-4);
                flex: 1;
                min-height: 0;
                overflow: hidden;
            }
            .sidebar {
                flex: 0 0 200px;
                border-inline-end: 1px solid var(--glass-border-subtle);
                padding-inline-end: var(--space-3);
            }
            .main {
                flex: 1;
                min-width: 0;
                min-height: 0;
                overflow: hidden;
                display: flex;
                flex-direction: column;
            }
            .kind-bar {
                flex-shrink: 0;
                padding-bottom: var(--space-3);
                border-bottom: 1px solid var(--glass-border-subtle);
            }
            .main-scroll {
                flex: 1;
                min-height: 0;
                overflow-y: auto;
            }
            .main-scroll .empty {
                min-height: 200px;
            }
            .grid {
                display: grid;
                ${responsiveColumns('auto-fill', 240)}
                gap: var(--space-3);
                align-content: start;
            }
            @container presets (max-width: 36rem) {
                .shell { flex-direction: column; gap: var(--space-2); }
                .sidebar {
                    ${categoryStrip}
                    flex: none;
                    padding: 0;
                    border: 0;
                }
            }
            .card {
                ${cardFrame}
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 2px solid var(--glass-border-subtle);
                background: var(--glass-solid-subtle);
                text-align: left;
                cursor: pointer;
                font: inherit;
                color: inherit;
            }
            .card:hover {
                border-color: var(--accent);
            }
            .card.selected {
                border-color: var(--accent);
                background: color-mix(in srgb, var(--accent) 12%, transparent);
            }
            .card-top {
                display: flex;
                align-items: flex-start;
                gap: var(--space-2);
            }
            .card-title {
                font-weight: 600;
                font-size: var(--text-sm);
                flex: 1;
                min-width: 0;
            }
            .chip-tpl {
                font-size: var(--text-xs);
                padding: 2px 8px;
                border-radius: var(--radius-full);
                background: var(--glass-tint-strong);
                color: var(--text-tertiary);
                white-space: nowrap;
            }
            .mono {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .card-desc {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                line-height: 1.4;
                margin: 0;
            }
            .empty {
                flex: 1;
                min-height: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .main .empty {
                flex: 1;
            }
            .footer-actions {
                display: flex;
                justify-content: flex-end;
                gap: var(--space-2);
                width: 100%;
            }
        `,
    ];

    private _templates: ResourceController;

    constructor() {
        super();
        this.size = 'xl';
        this._filterTemplateId = FILTER_ALL;
        this._kindFilter = KIND_FILTER_ALL;
        this._selectedKey = '';
        this._templates = this.useResource('networkle/templates', { autoload: true });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useEvent(this._templates.resource.events.LIST_LOADED, () => {
            this._ensureTemplateDetails();
        });
        this._ensureTemplateDetails();
    }

    override firstUpdated(changed: PropertyValues<this>): void {
        super.firstUpdated(changed);
        this._ensureTemplateDetails();
    }

    _ensureTemplateDetails() {
        const items = Array.isArray(this._templates.items) ? this._templates.items : [];
        for (const row of items) {
            const tid = typeof row.template_id === 'string' ? row.template_id : '';
            if (!tid.length) continue;
            const d = this._templates.byId[tid];
            if (!this._detailReady(d)) {
                this._templates.get(tid);
            }
        }
    }

    _detailReady(detail: unknown): detail is Record<string, unknown> {
        return isPlainRecord(detail) && Array.isArray(detail.types);
    }

    _allDetailsLoaded() {
        const items = Array.isArray(this._templates.items) ? this._templates.items : [];
        if (items.length === 0) {
            return true;
        }
        for (const row of items) {
            const id = typeof row.template_id === 'string' ? row.template_id : '';
            if (!id.length) continue;
            const d = this._templates.byId[id];
            if (!this._detailReady(d)) {
                return false;
            }
        }
        return true;
    }

    _presetRows() {
        const items = Array.isArray(this._templates.items) ? this._templates.items : [];
        const rows: Record<string, unknown>[] = [];
        for (const row of items) {
            const tid = typeof row.template_id === 'string' ? row.template_id : '';
            if (!tid.length) continue;
            const d = this._templates.byId[tid];
            if (!this._detailReady(d)) continue;
            const templateName = d.name;
            const tname = typeof templateName === 'string' && templateName.length > 0 ? templateName : tid;
            const types = d.types;
            if (!Array.isArray(types)) continue;
            for (const typ of types) {
                if (!isPlainRecord(typ)) continue;
                const typeId = typ.type_id;
                if (typeof typeId !== 'string' || typeId.length === 0) continue;
                rows.push({
                    key: `${tid}\u0000${typeId}`,
                    template_id: tid,
                    template_name: tname,
                    type: typ,
                });
            }
        }
        return rows;
    }

    _rowsAfterTemplateFilter() {
        const all = this._presetRows();
        if (this._filterTemplateId === FILTER_ALL) {
            return _dedupePresetRowsByTypeId(all);
        }
        return all.filter((r) => r.template_id === this._filterTemplateId);
    }

    _syncSelectionWithVisibleRows(visibleRows: readonly { key?: unknown }[]): void {
        const sel = this._selectedKey;
        if (typeof sel !== 'string' || sel.length === 0) {
            return;
        }
        const still = visibleRows.some((row) => row.key === sel);
        if (!still) {
            this._selectedKey = '';
        }
    }

    _filteredRows() {
        const byTpl = this._rowsAfterTemplateFilter();
        if (this._kindFilter === KIND_FILTER_ALL) {
            return byTpl;
        }
        return byTpl.filter((r) => _presetRowKind(r.type) === this._kindFilter);
    }

    _sidebarTemplateIds() {
        const items = Array.isArray(this._templates.items) ? this._templates.items : [];
        return items
            .map((row) => (typeof row.template_id === 'string' ? row.template_id : ''))
            .filter((id) => id.length > 0);
    }

    _templateLabel(templateId: string): string {
        const d = this._templates.byId[templateId];
        if (!isPlainRecord(d)) {
            return templateId;
        }
        const name = d.name;
        if (typeof name === 'string' && name.length > 0) {
            return name;
        }
        return templateId;
    }

    _selectCard(key: unknown) {
        if (typeof key !== 'string' || key.length === 0) {
            throw new Error('NetworkleEntityTypePresetPickerModal._selectCard: key required');
        }
        this._selectedKey = key;
    }

    _selectedSnapshot() {
        const key = this._selectedKey;
        if (typeof key !== 'string' || key.length === 0) {
            return null;
        }
        const rows = this._presetRows();
        const row = rows.find((r) => r.key === key);
        if (!row || !row.type || typeof row.type !== 'object') {
            return null;
        }
        return row.type;
    }

    _done() {
        const snap = this._selectedSnapshot();
        if (!snap) {
            this.toast('networkle:entity_type_preset_picker_modal.pick_first', { type: 'warning' });
            return;
        }
        this.dispatch(NETWORKLE_ENTITY_TYPE_PRESET_PICKER_APPLIED, { type_snapshot: snap });
        this.close();
    }

    _emptyMessage() {
        const total = this._presetRows().length;
        if (this._filterTemplateId === FILTER_ALL && total === 0) {
            return this.t('entity_type_preset_picker_modal.empty_no_presets');
        }
        const byTpl = this._rowsAfterTemplateFilter();
        if (byTpl.length > 0 && this._filteredRows().length === 0) {
            return this.t('entity_type_preset_picker_modal.empty_no_kind_match');
        }
        if (byTpl.length === 0 && this._filterTemplateId !== FILTER_ALL) {
            return this.t('entity_type_preset_picker_modal.empty_no_types');
        }
        return this.t('entity_type_preset_picker_modal.empty_no_types');
    }

    override renderHeader() {
        return this.t('entity_type_preset_picker_modal.title');
    }

    override renderBody() {
        const list = Array.isArray(this._templates.items) ? this._templates.items : [];
        const loading = list.length > 0 && !this._allDetailsLoaded();

        if (this._templates.loading && list.length === 0) {
            return html`
                <div class="content-area">
                    <platform-empty-state loading></platform-empty-state>
                </div>
            `;
        }

        if (list.length === 0) {
            return html`
                <div class="content-area">
                    <platform-empty-state icon="layers" title=${this.t('entity_type_preset_picker_modal.empty_no_templates')}></platform-empty-state>
                </div>
            `;
        }

        if (loading) {
            return html`
                <p class="intro">${this.t('entity_type_preset_picker_modal.intro')}</p>
                <div class="content-area">
                    <platform-empty-state loading></platform-empty-state>
                </div>
            `;
        }

        const filtered = this._filteredRows();
        const tplIds = this._sidebarTemplateIds();

        return html`
            <p class="intro">${this.t('entity_type_preset_picker_modal.intro')}</p>
            <div class="content-area">
                <div class="shell">
                    <nav class="sidebar category-list" aria-label=${this.t('entity_type_preset_picker_modal.sidebar_aria')}>
                        ${[FILTER_ALL, ...tplIds].map(tid => renderFilterTag(
                            tid === FILTER_ALL ? this.t('entity_type_preset_picker_modal.filter_all') : this._templateLabel(tid),
                            this._filterTemplateId === tid,
                            () => {
                                this._filterTemplateId = tid;
                                this._syncSelectionWithVisibleRows(this._filteredRows());
                            },
                        ))}
                    </nav>
                    <div class="main">
                        <div
                            class="filter-group spaced kind-bar"
                            role="group"
                            aria-label=${this.t('entity_type_preset_picker_modal.kind_bar_aria')}
                        >
                            ${[KIND_FILTER_ALL, KIND_NOTE, KIND_TASK, KIND_ENTITY].map(kind => renderFilterTag(
                                this.t(`entity_type_preset_picker_modal.filter_kind_${kind === KIND_FILTER_ALL ? 'all' : kind}`),
                                this._kindFilter === kind,
                                () => {
                                    this._kindFilter = kind;
                                    this._syncSelectionWithVisibleRows(this._filteredRows());
                                },
                            ))}
                        </div>
                        <div class="main-scroll">
                            ${filtered.length === 0
                                ? html`<platform-empty-state icon="search" title=${this._emptyMessage()}></platform-empty-state>`
                                : html`
                                      <div class="grid">
                                          ${filtered.map((r) => {
                                              const typ = r.type;
                                              if (!isPlainRecord(typ) || typeof typ.type_id !== 'string' || typ.type_id.length === 0) {
                                                  throw new Error('NetworkleEntityTypePresetPickerModal: type snapshot must include type_id');
                                              }
                                              const typeId = typ.type_id;
                                              const name =
                                                  typeof typ.name === 'string' && typ.name.length > 0
                                                      ? typ.name
                                                      : typeId;
                                              const desc =
                                                  typeof typ.description === 'string' &&
                                                  typ.description.length > 0
                                                      ? typ.description
                                                      : this.t('entity_type_preset_picker_modal.no_description');
                                              const selected = this._selectedKey === r.key;
                                              const iconName = _iconNameForPresetType(typ);
                                              return html`
                                                  <button
                                                      type="button"
                                                      class="card ${selected ? 'selected' : ''}"
                                                      @click=${() => this._selectCard(r.key)}
                                                  >
                                                      <div class="card-top">
                                                          <platform-icon
                                                              name=${iconName}
                                                              size="18"
                                                          ></platform-icon>
                                                          <span class="card-title">${name}</span>
                                                          <span class="chip-tpl">${r.template_name}</span>
                                                      </div>
                                                      <div class="mono">${typeId}</div>
                                                      <p class="card-desc">${desc}</p>
                                                  </button>
                                              `;
                                          })}
                                      </div>
                                  `}
                        </div>
                    </div>
                </div>
            </div>
        `;
    }

    override renderFooter() {
        const hasSelection = typeof this._selectedKey === 'string' && this._selectedKey.length > 0;
        return html`
            <div class="footer-actions">
                <button type="button" class="btn btn-secondary" @click=${() => this.close()}>
                    ${this.t('entity_type_preset_picker_modal.cancel')}
                </button>
                <button type="button" class="btn btn-primary" ?disabled=${!hasSelection} @click=${() => this._done()}>
                    ${this.t('entity_type_preset_picker_modal.done')}
                </button>
            </div>
        `;
    }
}

customElements.define('networkle-entity-type-preset-picker-modal', NetworkleEntityTypePresetPickerModal);
registerModalKind(NetworkleEntityTypePresetPickerModal.modalKind, 'networkle-entity-type-preset-picker-modal');
