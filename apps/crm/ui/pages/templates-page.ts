/**
 * CRMTemplatesPage — управление шаблонами пространств CRM (CRUD + типы).
 *
 * Левая колонка — список шаблонов и inline-форма создания нового. Правая —
 * метаданные выбранного шаблона; блок «Типы в шаблоне» и форма типа
 * в одной колонке: при редактировании/создании типа сетка карточек заменяется
 * на `crm-entity-type-editor` (как на `namespace-detail-page`).
 *
 * Состояние:
 *  - useResource('crm/templates', { autoload: true }) — список + get/create/remove.
 *  - useResource('crm/namespaces', { autoload: true }) — пространства для пилюль типа.
 *  - useOp('crm/template_update') — PUT метаданных выбранного шаблона.
 *  - useOp('crm/template_schema_options') — загрузка опций схемы (silent).
 *  - useOp('crm/template_type_upsert') — upsert типа в шаблоне.
 *  - useOp('crm/template_type_delete') — удаление типа.
 *  - useOp('crm/template_task_board_editor_state') — GET состояния редакторов досок (silent).
 *
 * После CREATE/REMOVE/UPSERT/DELETE — перезагружаем детали выбранного
 * шаблона, чтобы отрисовать актуальный список типов.
 * Стадии досок сохраняются через template_update с body.crm_settings.pipeline_stage_presets.
 */

import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-icon-picker.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-palette-color-picker.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/fields/platform-field.js';
import { listAvailableUiIcons } from '@platform/lib/utils/file-icons.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';

import '../components/entity-type-editor.js';
import '../components/namespace-note-defaults-fields.js';
import {
    normalizeDefaultNoteVoiceMode,
    parseNoteVoiceDefaultsFromCrmSettings,
} from '../_helpers/namespace-crm-note-defaults.js';
import {
    normalizeSchemaRows,
    buildSchemaFromRows,
} from '../components/schema-field-builder.js';
import { isSchemaFieldRow, type SchemaFieldRow } from '../components/schema-field-builder.js';
import { entityTypeNoteSubtreeLocked } from '../_helpers/entity-type-note-subtree-lock.js';
import {
    CRM_ENTITY_TYPE_CREATE_MODE_CHOSEN,
    CRM_ENTITY_TYPE_PRESET_PICKER_APPLIED,
} from '../_helpers/entity-type-create-events.js';
import { buildEntityTypeDraftFromTemplateTypeItem } from '../_helpers/entity-type-draft-from-preset.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';
import type {
    OpController,
    ResourceController,
} from '@platform/lib/base/use-resource.js';

function anyRecord(value: unknown): Record<string, unknown> | null {
    if (!isPlainRecord(value)) return null;
    const row: Record<string, unknown> = {};
    for (const [key, field] of Object.entries(value)) row[key] = field;
    return row;
}

const DEFAULT_TYPE_DRAFT = Object.freeze({
    type_id: '',
    name: '',
    description: '',
    prompt: '',
    required_fields_rows: Object.freeze([]),
    optional_fields_rows: Object.freeze([]),
    namespace_ids: Object.freeze([]),
    parent_type_id: '',
    icon: '',
    color: '',
    is_event: false,
    check_duplicates: true,
    is_context_anchor: false,
    is_voice_target: false,
    weight_coefficient: '1.0',
});

function folderIcon(value: unknown): string {
    return typeof value === 'string' && value.length > 0 ? value : 'folder';
}

function displayText(value: unknown): string {
    if (value === undefined || value === null || value === false || value === 0 || value === '') return '';
    if (typeof value === 'number' && !Number.isFinite(value)) return '';
    return String(value);
}

function blankToNull(value: string): string | null {
    const trimmed = value.trim();
    return trimmed.length === 0 ? null : trimmed;
}

interface CrmTemplateTypeDraft {
    type_id: string;
    name: string;
    description: string;
    prompt: string;
    required_fields_rows: SchemaFieldRow[];
    optional_fields_rows: SchemaFieldRow[];
    namespace_ids: string[];
    parent_type_id: string;
    icon: string;
    color: string;
    is_event: boolean;
    check_duplicates: boolean;
    is_context_anchor: boolean;
    is_voice_target: boolean;
    weight_coefficient: string;
}

interface CrmTemplateMetaDraft {
    name: string;
    description: string;
    icon: string;
    default_note_voice: string;
    show_note_voice_ui: boolean;
}

function schemaRows(value: unknown): SchemaFieldRow[] {
    if (!Array.isArray(value)) return [];
    if (!value.every(isSchemaFieldRow)) {
        throw new Error('entity type draft: schema rows are invalid');
    }
    return value;
}

function isStringItem(value: unknown): value is string {
    return typeof value === 'string';
}

function stringList(value: unknown): string[] {
    if (!Array.isArray(value)) return [];
    if (!value.every(isStringItem)) {
        throw new Error('entity type draft: namespace_ids must be strings');
    }
    return value;
}

function makeTypeDraft(overrides: Record<string, unknown> = {}): CrmTemplateTypeDraft {
    const draft: CrmTemplateTypeDraft = {
        ...DEFAULT_TYPE_DRAFT,
        required_fields_rows: [],
        optional_fields_rows: [],
        namespace_ids: [],
    };
    if (typeof overrides.type_id === 'string') draft.type_id = overrides.type_id;
    if (typeof overrides.name === 'string') draft.name = overrides.name;
    if (typeof overrides.description === 'string') draft.description = overrides.description;
    if (typeof overrides.prompt === 'string') draft.prompt = overrides.prompt;
    if (typeof overrides.parent_type_id === 'string') draft.parent_type_id = overrides.parent_type_id;
    if (typeof overrides.icon === 'string') draft.icon = overrides.icon;
    if (typeof overrides.color === 'string') draft.color = overrides.color;
    if (typeof overrides.is_event === 'boolean') draft.is_event = overrides.is_event;
    if (typeof overrides.check_duplicates === 'boolean') draft.check_duplicates = overrides.check_duplicates;
    if (typeof overrides.is_context_anchor === 'boolean') draft.is_context_anchor = overrides.is_context_anchor;
    if (typeof overrides.is_voice_target === 'boolean') draft.is_voice_target = overrides.is_voice_target;
    if (typeof overrides.weight_coefficient === 'string') draft.weight_coefficient = overrides.weight_coefficient;
    draft.required_fields_rows = schemaRows(overrides.required_fields_rows);
    draft.optional_fields_rows = schemaRows(overrides.optional_fields_rows);
    draft.namespace_ids = stringList(overrides.namespace_ids);
    return draft;
}

const DEFAULT_NEW_TEMPLATE_DRAFT = Object.freeze({
    template_id: '',
    name: '',
    description: '',
    icon: 'folder',
});

const TEMPLATE_UI_ICON_NAMES = Object.freeze(listAvailableUiIcons());

export class CRMTemplatesPage extends PlatformPage {
    static i18nNamespace = 'crm';

    static override properties: PropertyDeclarations = {
        _selectedTemplateId: { state: true },
        _showCreateForm: { state: true },
        _createDraft: { state: true },
        _typeDraft: { state: true },
        _editingTypeId: { state: true },
        _typeFormOpen: { state: true },
        _metaDraft: { state: true },
        _schemaOptions: { state: true },
    };
    declare _selectedTemplateId: string;
    declare _showCreateForm: boolean;
    declare _createDraft: { template_id: string; name: string; description: string; icon: string };
    declare _typeDraft: CrmTemplateTypeDraft;
    declare _editingTypeId: string;
    declare _typeFormOpen: boolean;
    declare _metaDraft: CrmTemplateMetaDraft | null;
    declare _schemaOptions: Record<string, unknown> | null;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }
            @media (max-width: 767px) {
                :host {
                    padding: var(--island-page-inset-compact);
                }
            }

            .scroll {
                flex: 1;
                min-height: 0;
                overflow-y: auto;
                overflow-x: hidden;
                padding: 0;
            }

            .breadcrumbs-wrap {
                flex-shrink: 0;
                padding: 0;
            }

            .layout {
                display: grid;
                gap: var(--space-3);
                grid-template-columns: minmax(280px, 360px) minmax(0, 1fr);
                align-items: start;
            }
            .right-column {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-width: 0;
            }

            .panel {
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
                padding: var(--space-4);
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-width: 0;
            }

            .panel-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
            }

            .panel-title {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                color: var(--text-primary);
                font-size: var(--text-base);
                font-weight: var(--font-semibold);
            }

            .panel-subtitle {
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }

            .templates-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }

            .tpl-card {
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-medium);
                padding: var(--space-3);
                cursor: pointer;
                transition:
                    border-color var(--motion-duration-micro),
                    background var(--motion-duration-micro),
                    transform var(--motion-duration-micro);
                font: inherit;
                color: inherit;
                text-align: left;
            }

            .tpl-card:hover {
                border-color: var(--accent);
                transform: translateY(-1px);
            }

            .tpl-card.active {
                border-color: var(--accent);
                background: color-mix(in srgb, var(--info) 12%, transparent);
            }

            .tpl-leading {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                margin-bottom: var(--space-1);
            }

            .tpl-name {
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
            }

            .tpl-desc {
                color: var(--text-secondary);
                font-size: var(--text-sm);
                line-height: 1.4;
                margin-bottom: var(--space-2);
            }

            .tpl-meta {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
            }

            .chip {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-full);
                padding: 2px var(--space-2);
                color: var(--text-secondary);
                background: var(--glass-solid-medium);
                font-size: var(--text-xs);
            }

            .mono {
                font-family: var(--font-mono);
            }

            platform-empty-state { padding: var(--space-6); }

            .field {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }

            .field-label {
                color: var(--text-secondary);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
            }
            .field-label-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex-wrap: wrap;
            }
            .field-label-row .field-label {
                margin: 0;
            }
            .panel-title-row-hint {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                flex-wrap: wrap;
            }
            .stage-header-row {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr) minmax(0, 0.9fr) auto;
                gap: var(--space-2);
                align-items: center;
                margin-bottom: var(--space-1);
            }
            @media (max-width: 720px) {
                .stage-header-row {
                    display: none;
                }
            }
            .stage-head-cell {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                min-width: 0;
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }
            .stage-head-cell.stage-head-actions {
                justify-content: flex-end;
            }

            .stage-row platform-field {
                min-width: 0;
            }

            .grid-2 {
                display: grid;
                gap: var(--space-3);
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
            }

            .actions-row {
                display: flex;
                gap: var(--space-2);
                flex-wrap: wrap;
            }

            .btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                border-radius: var(--radius-md);
                padding: var(--space-2) var(--space-4);
                cursor: pointer;
                font: inherit;
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                border: 1px solid transparent;
            }

            .btn:disabled {
                opacity: 0.5;
                cursor: not-allowed;
            }

            .btn-primary {
                background: var(--accent);
                color: var(--platform-btn-primary-text);
                border-color: var(--accent);
            }

            .btn-primary:hover:not(:disabled) {
                filter: brightness(1.1);
            }

            .btn-soft {
                background: var(--glass-solid-medium);
                color: var(--text-primary);
                border-color: var(--glass-border-subtle);
            }

            .btn-soft:hover:not(:disabled) {
                border-color: var(--accent);
            }

            .btn-danger {
                background: transparent;
                color: var(--error);
                border-color: var(--error);
            }

            .btn-danger:hover:not(:disabled) {
                background: var(--error);
                color: white;
            }

            .types-grid {
                display: grid;
                gap: var(--space-2);
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
            }

            .type-card {
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                background: var(--glass-solid-medium);
                padding: var(--space-3);
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }

            .type-title {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
            }

            .hint {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                line-height: 1.4;
            }

            .chips {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-1);
            }

            .panel-title .panel-back {
                flex-shrink: 0;
                padding: var(--space-1);
                min-width: 36px;
                min-height: 36px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }

            @media (max-width: 980px) {
                .layout {
                    grid-template-columns: 1fr;
                }
            }

            .center {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-3);
                padding: var(--space-6);
                color: var(--text-tertiary);
            }

            .templates-stack {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-width: 0;
            }

            .task-board-board {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 1px solid var(--crm-stroke);
                border-radius: var(--radius-md);
                background: var(--crm-surface-muted);
            }
            .task-board-board-head {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                min-width: 0;
            }
            .task-board-board-head-top {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                min-width: 0;
            }
            .task-board-board-title {
                font-weight: 600;
                color: var(--text-primary);
                min-width: 0;
            }
            .task-board-add-stage {
                flex-shrink: 0;
                padding: var(--space-2);
                min-width: 40px;
                min-height: 40px;
            }
            .stage-row {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr) minmax(0, 0.9fr) auto;
                gap: var(--space-2);
                align-items: center;
            }
            @media (max-width: 720px) {
                .stage-row {
                    grid-template-columns: 1fr;
                }
            }
            .stage-row-actions {
                display: inline-flex;
                flex-wrap: wrap;
                gap: var(--space-1);
                justify-content: flex-end;
            }
            .stage-color-picker {
                min-width: 0;
            }
        `,
    ];

    private _templates: ResourceController;
    private _namespaces: ResourceController;
    private _updateMetaOp: OpController;
    private _schemaOptionsOp: OpController;
    private _upsertTypeOp: OpController;
    private _deleteTypeOp: OpController;
    private _creatingTemplate: boolean;
    private _savingMeta: boolean;
    private _savingType: boolean;
    private _deletingTemplate: boolean;

    constructor() {
        super();
        this._selectedTemplateId = '';
        this._showCreateForm = false;
        this._createDraft = { ...DEFAULT_NEW_TEMPLATE_DRAFT };
        this._typeDraft = makeTypeDraft();
        this._editingTypeId = '';
        this._typeFormOpen = false;
        this._metaDraft = null;
        this._schemaOptions = null;
        this._creatingTemplate = false;
        this._savingMeta = false;
        this._savingType = false;
        this._deletingTemplate = false;
        this._templates = this.useResource('crm/templates', { autoload: true });
        this._namespaces = this.useResource('crm/namespaces', { autoload: true });
        this._updateMetaOp = this.useOp('crm/template_update');
        this._schemaOptionsOp = this.useOp('crm/template_schema_options');
        this._upsertTypeOp = this.useOp('crm/template_type_upsert');
        this._deleteTypeOp = this.useOp('crm/template_type_delete');
    }

    _fieldLabelWithHint(labelKey: string, hintKey: string): TemplateResult {
        return html`
            <div class="field-label-row">
                <span class="field-label">${this.t(labelKey)}</span>
                <platform-help-hint
                    .text=${this.t(hintKey)}
                    label=${this.t('templates_page.field_hint_button_aria')}
                ></platform-help-hint>
            </div>
        `;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._schemaOptionsOp.run(null);
        this.useEvent(this._schemaOptionsOp.op.events.SUCCEEDED, (event) => {
            const payload = anyRecord(event.payload);
            if (payload === null) return;
            if (payload.result === null) {
                this._schemaOptions = null;
                return;
            }
            const result = anyRecord(payload.result);
            if (result === null) return;
            this._schemaOptions = result;
        });
        this.useEvent(this._templates.resource.events.LIST_LOADED, () => {
            this._maybeAutoSelect();
        });
        this.useEvent(this._templates.resource.events.CREATED, (event) => {
            const payload = anyRecord(event.payload);
            const item = payload === null ? null : anyRecord(payload.item);
            if (item === null || typeof item.template_id !== 'string') {
                return;
            }
            this._creatingTemplate = false;
            this._showCreateForm = false;
            this._createDraft = { ...DEFAULT_NEW_TEMPLATE_DRAFT };
            this._selectTemplate(item.template_id);
        });
        this.useEvent(this._templates.resource.events.CREATE_FAILED, () => {
            this._creatingTemplate = false;
        });
        this.useEvent(this._templates.resource.events.REMOVED, (event) => {
            const payload = anyRecord(event.payload);
            const removedId = payload === null ? undefined : payload.template_id;
            if (removedId === this._selectedTemplateId) {
                this._selectedTemplateId = '';
                this._metaDraft = null;
                this._typeDraft = makeTypeDraft();
                this._editingTypeId = '';
                this._typeFormOpen = false;
            }
            this._deletingTemplate = false;
        });
        this.useEvent(this._templates.resource.events.ITEM_LOADED, (event) => {
            const payload = anyRecord(event.payload);
            this._hydrateMetaDraft(payload === null ? null : anyRecord(payload.item));
        });
        this.useEvent(this._updateMetaOp.op.events.SUCCEEDED, (event) => {
            this._savingMeta = false;
            const payload = anyRecord(event.payload);
            this._hydrateMetaDraft(payload === null ? null : anyRecord(payload.result));
        });
        this.useEvent(this._updateMetaOp.op.events.FAILED, () => {
            this._savingMeta = false;
        });
        this.useEvent(this._upsertTypeOp.op.events.SUCCEEDED, () => {
            this._savingType = false;
            this._typeFormOpen = false;
            this._typeDraft = makeTypeDraft();
            this._editingTypeId = '';
            if (this._selectedTemplateId) {
                this._templates.get(this._selectedTemplateId);
            }
        });
        this.useEvent(this._upsertTypeOp.op.events.FAILED, () => {
            this._savingType = false;
        });
        this.useEvent(this._deleteTypeOp.op.events.SUCCEEDED, () => {
            this._typeFormOpen = false;
            this._typeDraft = makeTypeDraft();
            this._editingTypeId = '';
            if (this._selectedTemplateId) {
                this._templates.get(this._selectedTemplateId);
            }
        });
        this.useEvent(CRM_ENTITY_TYPE_CREATE_MODE_CHOSEN, (event) => {
            const p = anyRecord(event.payload);
            if (p === null) {
                throw new Error('CRMTemplatesPage: create_mode_chosen payload required');
            }
            if (p.mode === 'blank') {
                this._openNewTypeForm();
                return;
            }
            if (p.mode === 'from_presets') {
                this.openModal('crm.entity_type_preset_picker');
                return;
            }
            throw new Error('CRMTemplatesPage: create_mode_chosen unknown mode');
        });
        this.useEvent(CRM_ENTITY_TYPE_PRESET_PICKER_APPLIED, (event) => {
            const p = anyRecord(event.payload);
            if (p === null) {
                throw new Error('CRMTemplatesPage: preset_picker_applied payload required');
            }
            const snap = anyRecord(p.type_snapshot);
            if (snap === null || typeof snap.type_id !== 'string') {
                throw new Error('CRMTemplatesPage: preset_picker_applied type_snapshot required');
            }
            this._editingTypeId = '';
            this._typeDraft = buildEntityTypeDraftFromTemplateTypeItem(
                snap,
                this._templateDetailTypeCatalogRows(),
                makeTypeDraft,
                { namespaceIds: true },
            );
            this._typeFormOpen = true;
        });
    }

    _maybeAutoSelect() {
        const list = this._templates.items;
        if (list.length === 0) {
            this._selectedTemplateId = '';
            return;
        }
        if (!this._selectedTemplateId || !list.some((t: Record<string, unknown>) => t.template_id === this._selectedTemplateId)) {
            const first = list[0];
            if (!isPlainRecord(first) || typeof first.template_id !== 'string') {
                throw new Error('CRMTemplatesPage: template_id required');
            }
            this._selectTemplate(first.template_id);
        }
    }

    _selectTemplate(templateId: unknown): void {
        if (typeof templateId !== 'string' || templateId.length === 0) {
            throw new Error('CRMTemplatesPage._selectTemplate: templateId required');
        }
        this._selectedTemplateId = templateId;
        this._typeFormOpen = false;
        this._typeDraft = makeTypeDraft();
        this._editingTypeId = '';
        const cached = anyRecord(this._templates.byId[templateId]);
        if (cached && Array.isArray(cached.types)) {
            const cs = isPlainRecord(cached.crm_settings) ? cached.crm_settings : null;
            const p = parseNoteVoiceDefaultsFromCrmSettings(cs);
            this._metaDraft = {
                name: displayText(cached.name),
                description: displayText(cached.description),
                icon: folderIcon(cached.icon),
                default_note_voice: p.defaultNoteVoiceMode,
                show_note_voice_ui: p.showNoteVoiceUi,
            };
        } else {
            this._metaDraft = null;
        }
        this._templates.get(templateId);
    }

    _resolveIcon(value: unknown): string {
        const trimmed = typeof value === 'string' ? value.trim() : '';
        return trimmed.length > 0 ? trimmed : 'folder';
    }

    _toggleCreateForm() {
        this._showCreateForm = !this._showCreateForm;
        if (!this._showCreateForm) {
            this._createDraft = { ...DEFAULT_NEW_TEMPLATE_DRAFT };
        }
    }

    _updateNewDraft(field: string, value: unknown): void {
        this._createDraft = { ...this._createDraft, [field]: value };
    }

    _onCreateSubmit(event: Event) {
        event.preventDefault();
        const templateId = this._createDraft.template_id.trim();
        const name = this._createDraft.name.trim();
        if (templateId.length === 0 || name.length === 0) {
            this.toast('templates_page.err_id_name_required', { type: 'error' });
            return;
        }
        this._creatingTemplate = true;
        this._templates.create({
            template_id: templateId,
            name,
            description: blankToNull(this._createDraft.description),
            icon: blankToNull(this._createDraft.icon),
        });
    }

    async _onDeleteTemplate() {
        if (!this._selectedTemplateId || !this._metaDraft) {
            throw new Error('CRMTemplatesPage._onDeleteTemplate: template not selected');
        }
        const confirmed = await platformConfirm(
            this.t('templates_page.confirm_delete_template_msg', {
                name: this._metaDraft.name || this._selectedTemplateId,
            }),
            {
                title: this.t('templates_page.confirm_delete_template_title'),
                variant: 'danger',
                confirmText: this.t('templates_page.delete_template'),
                cancelText: this.t('templates_page.btn_cancel'),
            },
        );
        if (!confirmed) {
            return;
        }
        this._deletingTemplate = true;
        this._templates.remove(this._selectedTemplateId);
    }

    _updateMetaField(field: string, value: unknown): void {
        if (!this._metaDraft) {
            throw new Error('CRMTemplatesPage._updateMetaField: meta draft not initialized');
        }
        this._metaDraft = { ...this._metaDraft, [field]: value };
    }

    _metaIconPickerIcons(current: unknown): readonly string[] {
        const cur = typeof current === 'string' ? current.trim() : '';
        if (cur.length > 0 && !TEMPLATE_UI_ICON_NAMES.includes(cur)) {
            return [cur, ...TEMPLATE_UI_ICON_NAMES];
        }
        return TEMPLATE_UI_ICON_NAMES;
    }

    _onMetaIconChange(event: CustomEvent) {
        const v = event && event.detail && event.detail.value;
        this._updateMetaField('icon', typeof v === 'string' ? v : '');
    }

    _onTemplateNoteVoiceFromChild(e: CustomEvent) {
        if (!this._metaDraft) {
            return;
        }
        const d = e.detail;
        if (d === undefined || d === null || typeof d !== 'object' || typeof d.value !== 'string') {
            return;
        }
        const v = d.value;
        if (v !== 'none' && v !== 'last' && v !== 'self') {
            return;
        }
        this._metaDraft = { ...this._metaDraft, default_note_voice: v };
    }

    _onTemplateNoteShowUiFromChild(e: CustomEvent) {
        if (!this._metaDraft) {
            return;
        }
        const d = e.detail;
        if (d === undefined || d === null || typeof d !== 'object' || typeof d.value !== 'boolean') {
            return;
        }
        this._metaDraft = { ...this._metaDraft, show_note_voice_ui: d.value };
    }

    _onNewTemplateIconChange(event: CustomEvent) {
        const v = event && event.detail && event.detail.value;
        this._updateNewDraft('icon', typeof v === 'string' ? v : '');
    }

    _onSaveMeta() {
        if (!this._selectedTemplateId || !this._metaDraft) {
            throw new Error('CRMTemplatesPage._onSaveMeta: template not selected');
        }
        const name = this._metaDraft.name.trim();
        if (name.length === 0) {
            this.toast('templates_page.err_name_required', { type: 'error' });
            return;
        }
        this._savingMeta = true;
        const voiceMode = normalizeDefaultNoteVoiceMode(this._metaDraft.default_note_voice);
        this._updateMetaOp.run({
            template_id: this._selectedTemplateId,
            name,
            description: blankToNull(this._metaDraft.description),
            icon: blankToNull(this._metaDraft.icon),
            crm_settings: {
                default_note_voice: voiceMode,
                show_note_voice_ui: this._metaDraft.show_note_voice_ui === true,
            },
        });
    }

    _setSchemaRows(section: string, rows: SchemaFieldRow[]): void {
        if (section !== 'required_fields_rows' && section !== 'optional_fields_rows') {
            throw new Error(`CRMTemplatesPage._setSchemaRows: unknown section "${section}"`);
        }
        this._typeDraft = { ...this._typeDraft, [section]: rows };
    }

    _toggleTypeNamespace(namespaceName: unknown, enabled: boolean): void {
        if (typeof namespaceName !== 'string' || namespaceName.length === 0) {
            throw new Error('CRMTemplatesPage._toggleTypeNamespace: namespaceName required');
        }
        const current = Array.isArray(this._typeDraft.namespace_ids)
            ? this._typeDraft.namespace_ids
            : [];
        const next = enabled
            ? [...new Set([...current, namespaceName])]
            : current.filter((item: string) => item !== namespaceName);
        this._typeDraft = { ...this._typeDraft, namespace_ids: next };
    }

    _onTypeDraftChanged(event: CustomEvent) {
        const next = event && event.detail && event.detail.typeDraft;
        if (!next) {
            return;
        }
        this._typeDraft = next;
    }

    _onSchemaRowsFromEditor(event: CustomEvent) {
        const detail = event && event.detail;
        if (!detail
            || (detail.section !== 'required_fields_rows' && detail.section !== 'optional_fields_rows')) {
            return;
        }
        this._setSchemaRows(detail.section, detail.rows);
    }

    _onNamespaceToggledFromEditor(event: CustomEvent) {
        const detail = event && event.detail;
        if (!detail || typeof detail.namespaceName !== 'string' || detail.namespaceName.length === 0) {
            return;
        }
        this._toggleTypeNamespace(detail.namespaceName, detail.enabled === true);
    }

    _hydrateMetaDraft(item: Record<string, unknown> | null): void {
        if (!item || item.template_id !== this._selectedTemplateId) {
            return;
        }
        const cs = isPlainRecord(item.crm_settings) ? item.crm_settings : null;
        const p = parseNoteVoiceDefaultsFromCrmSettings(cs);
        this._metaDraft = {
            name: displayText(item.name),
            description: displayText(item.description),
            icon: folderIcon(item.icon),
            default_note_voice: p.defaultNoteVoiceMode,
            show_note_voice_ui: p.showNoteVoiceUi,
        };
    }

    _openNewTypeForm() {
        this._editingTypeId = '';
        this._typeDraft = makeTypeDraft();
        this._typeFormOpen = true;
    }

    _templateDetailTypeCatalogRows(): { type_id: string; parent_type_id: string }[] {
        const detail = this._templates.byId[this._selectedTemplateId];
        const types = detail && Array.isArray(detail.types) ? detail.types : [];
        return types.map((row: Record<string, unknown>) => ({
            type_id: typeof row.type_id === 'string' ? row.type_id : '',
            parent_type_id:
                typeof row.parent_type_id === 'string' && row.parent_type_id.length > 0
                    ? row.parent_type_id
                    : '',
        }));
    }

    _editType(item: Record<string, unknown>): void {
        if (!item || typeof item.type_id !== 'string') {
            throw new Error('CRMTemplatesPage._editType: item.type_id required');
        }
        this._editingTypeId = item.type_id;
        this._typeFormOpen = true;
        const catalogRows = this._templateDetailTypeCatalogRows();
        const parentId = typeof item.parent_type_id === 'string' ? item.parent_type_id : '';
        const noteLocked = entityTypeNoteSubtreeLocked(
            { type_id: item.type_id, parent_type_id: parentId },
            catalogRows,
        );
        this._typeDraft = {
            type_id: item.type_id,
            name: displayText(item.name),
            description: displayText(item.description),
            prompt: displayText(item.prompt),
            required_fields_rows: normalizeSchemaRows(item.required_fields && typeof item.required_fields === 'object' ? item.required_fields : {}),
            optional_fields_rows: normalizeSchemaRows(item.optional_fields && typeof item.optional_fields === 'object' ? item.optional_fields : {}),
            namespace_ids: Array.isArray(item.namespace_ids) ? [...item.namespace_ids] : [],
            parent_type_id: parentId,
            icon: displayText(item.icon),
            color: displayText(item.color),
            is_event: item.is_event === true,
            check_duplicates: item.check_duplicates !== false,
            is_context_anchor: noteLocked ? false : item.is_context_anchor === true,
            is_voice_target: noteLocked ? false : item.is_voice_target === true,
            weight_coefficient: String(item.weight_coefficient === undefined ? 1 : item.weight_coefficient),
        };
    }

    _resetTypeDraft() {
        this._typeFormOpen = false;
        this._typeDraft = makeTypeDraft();
        this._editingTypeId = '';
    }

    _getParentTypeOptions(): string[] {
        const detail = this._templates.byId[this._selectedTemplateId];
        const fromTemplate = detail && Array.isArray(detail.types)
            ? detail.types
                .map((item: Record<string, unknown>) => item.type_id)
                .filter((item: unknown): item is string => typeof item === 'string' && item.length > 0)
            : [];
        return [...new Set(['note', 'task', ...fromTemplate])];
    }

    _onUpsertType() {
        if (!this._selectedTemplateId) {
            throw new Error('CRMTemplatesPage._onUpsertType: template not selected');
        }
        if (!this._schemaOptions) {
            this.toast('templates_page.err_schema_not_loaded', { type: 'error' });
            return;
        }
        const typeId = this._typeDraft.type_id.trim();
        const name = this._typeDraft.name.trim();
        if (typeId.length === 0 || name.length === 0) {
            this.toast('templates_page.err_type_id_name_required', { type: 'error' });
            return;
        }
        const requiredFields = buildSchemaFromRows(
            this._typeDraft.required_fields_rows,
            this.t('schema_sections.required_fields'),
            this._schemaOptions,
            (k, v) => this.t(k, v),
        );
        const optionalFields = buildSchemaFromRows(
            this._typeDraft.optional_fields_rows,
            this.t('schema_sections.optional_fields'),
            this._schemaOptions,
            (k, v) => this.t(k, v),
        );
        for (const key of Object.keys(requiredFields)) {
            if (Object.prototype.hasOwnProperty.call(optionalFields, key)) {
                throw new Error(this.t('errors.key_both_sections', { key }));
            }
        }
        const namespaceIds = Array.isArray(this._typeDraft.namespace_ids)
            ? this._typeDraft.namespace_ids
            : [];
        const normalizedNamespaceIds = namespaceIds
            .map((item) => (typeof item === 'string' ? item.trim() : ''))
            .filter((item) => item.length > 0);
        const noteLocked = entityTypeNoteSubtreeLocked(this._typeDraft, this._templateDetailTypeCatalogRows());
        this._savingType = true;
        this._upsertTypeOp.run({
            template_id: this._selectedTemplateId,
            type_id: typeId,
            parent_type_id: blankToNull(this._typeDraft.parent_type_id),
            name,
            description: blankToNull(this._typeDraft.description),
            prompt: blankToNull(this._typeDraft.prompt),
            required_fields: requiredFields,
            optional_fields: optionalFields,
            namespace_ids: [...new Set(normalizedNamespaceIds)],
            icon: blankToNull(this._typeDraft.icon),
            color: blankToNull(this._typeDraft.color),
            is_event: this._typeDraft.is_event === true,
            check_duplicates: this._typeDraft.check_duplicates !== false,
            is_context_anchor: noteLocked ? false : this._typeDraft.is_context_anchor === true,
            is_voice_target: noteLocked ? false : this._typeDraft.is_voice_target === true,
            weight_coefficient: Number.parseFloat(this._typeDraft.weight_coefficient || '1') || 1,
        });
    }

    async _onDeleteType(typeId: string): Promise<void> {
        if (!this._selectedTemplateId) {
            throw new Error('CRMTemplatesPage._onDeleteType: template not selected');
        }
        if (typeof typeId !== 'string' || typeId.length === 0) {
            throw new Error('CRMTemplatesPage._onDeleteType: typeId required');
        }
        const confirmed = await platformConfirm(
            this.t('templates_page.confirm_delete_type_msg', { type_id: typeId }),
            {
                title: this.t('templates_page.confirm_delete_type_title'),
                variant: 'danger',
                confirmText: this.t('templates_page.delete_type'),
                cancelText: this.t('templates_page.btn_cancel'),
            },
        );
        if (!confirmed) {
            return;
        }
        this._deleteTypeOp.run({
            template_id: this._selectedTemplateId,
            type_id: typeId,
        });
    }

    override render(): TemplateResult {
        const templates = this._templates.items;
        const selectedDetail = this._selectedTemplateId
            ? this._templates.byId[this._selectedTemplateId]
            : null;
        const types = selectedDetail && Array.isArray(selectedDetail.types) ? selectedDetail.types : [];
        return html`
            <div class="breadcrumbs-wrap">
                <platform-breadcrumbs></platform-breadcrumbs>
            </div>
            <page-header
                title=${this.t('templates_page.title')}
                subtitle=${this.t('templates_page.subtitle')}
            ></page-header>
            <div class="scroll">
                <div class="templates-stack">
                    <div class="layout">
                        ${this._renderLeftPanel(templates)}
                        ${this._renderRightPanel(selectedDetail, types)}
                    </div>
                </div>
            </div>
        `;
    }

    _renderLeftPanel(templates: readonly Record<string, unknown>[]): TemplateResult {
        return html`
            <div class="panel">
                <div class="panel-header">
                    <span class="panel-title">
                        <platform-icon name="folder" size="18"></platform-icon>
                        ${this.t('templates_page.section_templates')}
                    </span>
                    <button
                        class="btn ${this._showCreateForm ? 'btn-soft' : 'btn-primary'}"
                        type="button"
                        ?disabled=${this._creatingTemplate}
                        @click=${this._toggleCreateForm}
                    >
                        ${this._showCreateForm
                            ? this.t('templates_page.btn_cancel')
                            : this.t('templates_page.create_btn')}
                    </button>
                </div>
                ${this._showCreateForm ? this._renderCreateForm() : ''}
                ${this._templates.loading && templates.length === 0
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : templates.length > 0 ? html`
                    <div class="templates-list">
                        ${templates.map((tpl) => this._renderTemplateCard(tpl))}
                    </div>
                ` : html`<platform-empty-state icon="list" title=${this.t('templates_page.empty')}></platform-empty-state>`}
            </div>
        `;
    }

    _renderCreateForm(): TemplateResult {
        return html`
            <form @submit=${this._onCreateSubmit} class="panel" style="background: var(--glass-solid-medium);">
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t('templates_page.label_template_id')}
                    .hint=${this.t('templates_page.label_template_id_hint')}
                    .placeholder=${this.t('templates_page.ph_template_id')}
                    .value=${this._createDraft.template_id}
                    ?disabled=${this._creatingTemplate}
                    @change=${(e: CustomEvent) => this._updateNewDraft(
                        'template_id',
                        typeof e.detail.value === 'string' ? e.detail.value : '',
                    )}
                ></platform-field>
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t('templates_page.label_name')}
                    .hint=${this.t('templates_page.label_name_hint')}
                    .placeholder=${this.t('templates_page.ph_template_name')}
                    .value=${this._createDraft.name}
                    ?disabled=${this._creatingTemplate}
                    @change=${(e: CustomEvent) => this._updateNewDraft(
                        'name',
                        typeof e.detail.value === 'string' ? e.detail.value : '',
                    )}
                ></platform-field>
                <platform-field
                    type="text"
                    mode="edit"
                    .label=${this.t('templates_page.label_description')}
                    .hint=${this.t('templates_page.label_description_hint')}
                    .placeholder=${this.t('templates_page.ph_template_description')}
                    .value=${this._createDraft.description}
                    ?disabled=${this._creatingTemplate}
                    @change=${(e: CustomEvent) => this._updateNewDraft(
                        'description',
                        typeof e.detail.value === 'string' ? e.detail.value : '',
                    )}
                ></platform-field>
                    <div class="field">
                        ${this._fieldLabelWithHint(
                            'templates_page.label_icon',
                            'templates_page.label_icon_hint',
                        )}
                        <platform-icon-picker
                            .value=${this._createDraft.icon}
                            .icons=${this._metaIconPickerIcons(this._createDraft.icon)}
                            placeholder=${this.t('templates_page.icon_picker_placeholder')}
                            ?disabled=${this._creatingTemplate}
                            @change=${this._onNewTemplateIconChange}
                        ></platform-icon-picker>
                    </div>
                <div class="actions-row">
                    <button
                        type="submit"
                        class="btn btn-primary"
                        ?disabled=${this._creatingTemplate
                            || this._createDraft.template_id.trim().length === 0
                            || this._createDraft.name.trim().length === 0}
                    >
                        ${this._creatingTemplate
                            ? this.t('templates_page.btn_creating')
                            : this.t('templates_page.btn_create')}
                    </button>
                </div>
            </form>
        `;
    }

    _renderTemplateCard(tpl: Record<string, unknown>): TemplateResult {
        const active = tpl.template_id === this._selectedTemplateId;
        const typesCount = Array.isArray(tpl.entity_type_ids)
            ? tpl.entity_type_ids.length
            : Array.isArray(tpl.types) ? tpl.types.length : 0;
        return html`
            <button
                type="button"
                class="tpl-card ${active ? 'active' : ''}"
                @click=${() => this._selectTemplate(tpl.template_id)}
            >
                <div class="tpl-leading">
                    <platform-icon name=${this._resolveIcon(tpl.icon)} size="18"></platform-icon>
                    <span class="tpl-name">${tpl.name}</span>
                </div>
                ${tpl.description
                    ? html`<div class="tpl-desc">${tpl.description}</div>`
                    : ''}
                <div class="tpl-meta">
                    <span class="chip mono">${tpl.template_id}</span>
                    <span class="chip">${this.t('templates_page.types_count', { count: String(typesCount) })}</span>
                </div>
            </button>
        `;
    }

    _renderRightPanel(detail: Record<string, unknown> | null | undefined, types: readonly Record<string, unknown>[]): TemplateResult {
        if (!this._selectedTemplateId) {
            return html`
                <div class="right-column">
                    <div class="panel">
                        <platform-empty-state icon="file-text" title=${this.t('templates_page.no_template_selected')}></platform-empty-state>
                    </div>
                </div>
            `;
        }
        if (!detail || !this._metaDraft) {
            return html`
                <div class="right-column">
                    <div class="panel">
                        <platform-empty-state loading></platform-empty-state>
                    </div>
                </div>
            `;
        }
        return html`
            <div class="right-column">
                ${this._renderMetaPanel(detail)}
                ${this._typeFormOpen
                    ? this._renderTypeFormPanel()
                    : this._renderTypesListPanel(types)}
            </div>
        `;
    }

    _renderMetaPanel(detail: Record<string, unknown>): TemplateResult {
        const meta = this._metaDraft;
        if (!meta) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        return html`
            <div class="panel">
                <div class="panel-header">
                    <span class="panel-title panel-title-row-hint">
                        <platform-icon name="edit" size="18"></platform-icon>
                        <span>${this.t('templates_page.meta_section')}</span>
                        <platform-help-hint
                            .text=${this.t('templates_page.meta_section_hint')}
                            label=${this.t('templates_page.field_hint_button_aria')}
                        ></platform-help-hint>
                    </span>
                    <span class="chip mono">${detail.template_id}</span>
                </div>
                <div class="grid-2">
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('templates_page.label_name')}
                        .hint=${this.t('templates_page.label_name_hint')}
                        .value=${meta.name}
                        ?disabled=${this._savingMeta || this._deletingTemplate}
                        @change=${(e: CustomEvent) => this._updateMetaField(
                            'name',
                            typeof e.detail.value === 'string' ? e.detail.value : '',
                        )}
                    ></platform-field>
                    <div class="field">
                        ${this._fieldLabelWithHint(
                            'templates_page.label_icon',
                            'templates_page.label_icon_hint',
                        )}
                        <platform-icon-picker
                            .value=${meta.icon}
                            .icons=${this._metaIconPickerIcons(meta.icon)}
                            placeholder=${this.t('templates_page.icon_picker_placeholder')}
                            ?disabled=${this._savingMeta || this._deletingTemplate}
                            @change=${this._onMetaIconChange}
                        ></platform-icon-picker>
                    </div>
                </div>
                <platform-field
                    type="text"
                    mode="edit"
                    .label=${this.t('templates_page.label_description')}
                    .hint=${this.t('templates_page.label_description_hint')}
                    .value=${meta.description}
                    ?disabled=${this._savingMeta || this._deletingTemplate}
                    @change=${(e: CustomEvent) => this._updateMetaField(
                        'description',
                        typeof e.detail.value === 'string' ? e.detail.value : '',
                    )}
                ></platform-field>
                <crm-namespace-note-defaults-fields
                    .defaultNoteVoiceMode=${normalizeDefaultNoteVoiceMode(meta.default_note_voice)}
                    .showNoteVoiceUi=${meta.show_note_voice_ui !== false}
                    ?disabled=${this._savingMeta || this._deletingTemplate}
                    @default-note-voice-change=${this._onTemplateNoteVoiceFromChild}
                    @show-note-voice-ui-change=${this._onTemplateNoteShowUiFromChild}
                ></crm-namespace-note-defaults-fields>
                <div class="actions-row">
                    <button
                        class="btn btn-primary"
                        type="button"
                        ?disabled=${this._savingMeta || this._deletingTemplate}
                        @click=${this._onSaveMeta}
                    >
                        ${this._savingMeta
                            ? this.t('templates_page.btn_saving')
                            : this.t('templates_page.save_meta')}
                    </button>
                    <button
                        class="btn btn-danger"
                        type="button"
                        ?disabled=${this._savingMeta || this._deletingTemplate}
                        @click=${this._onDeleteTemplate}
                    >
                        ${this.t('templates_page.delete_template')}
                    </button>
                </div>
            </div>
        `;
    }

    _renderTypesListPanel(types: readonly Record<string, unknown>[]): TemplateResult {
        return html`
            <div class="panel">
                <div class="panel-header">
                    <span class="panel-title">
                        <platform-icon name="list" size="18"></platform-icon>
                        ${this.t('templates_page.types_section')}
                    </span>
                    <span class="actions-row" style="flex-wrap: nowrap; align-items: center;">
                        <span class="chip">${this.t('templates_page.types_count', { count: String(types.length) })}</span>
                        <button
                            class="btn btn-soft"
                            type="button"
                            @click=${() => this.openModal('crm.entity_type_create_mode')}
                        >
                            ${this.t('templates_page.action_new_type')}
                        </button>
                    </span>
                </div>
                ${types.length > 0 ? html`
                    <div class="types-grid">
                        ${types.map((item) => this._renderTypeCard(item))}
                    </div>
                ` : html`<platform-empty-state icon="columns" title=${this.t('templates_page.no_types')}></platform-empty-state>`}
            </div>
        `;
    }

    _renderTypeCard(item: Record<string, unknown>): TemplateResult {
        const namespaceIds = Array.isArray(item.namespace_ids) ? item.namespace_ids : [];
        return html`
            <div class="type-card">
                <div class="type-title">
                    <platform-icon name=${this._resolveIcon(item.icon)} size="16"></platform-icon>
                    <span>${item.name}</span>
                </div>
                <div class="hint mono">${item.type_id}</div>
                ${item.description
                    ? html`<div class="hint">${item.description}</div>`
                    : html`<div class="hint">${this.t('templates_page.no_description')}</div>`}
                ${namespaceIds.length > 0 ? html`
                    <div class="chips">
                        ${namespaceIds.map((nsId) => html`<span class="chip mono">${nsId}</span>`)}
                    </div>
                ` : ''}
                <div class="actions-row">
                    <button
                        class="btn btn-soft"
                        type="button"
                        @click=${() => this._editType(item)}
                    >
                        ${this.t('templates_page.edit_type')}
                    </button>
                    <button
                        class="btn btn-danger"
                        type="button"
                        @click=${() => {
                            if (typeof item.type_id !== 'string' || item.type_id.length === 0) {
                                throw new Error('CRMTemplatesPage: type_id required');
                            }
                            void this._onDeleteType(item.type_id);
                        }}
                    >
                        ${this.t('templates_page.delete_type')}
                    </button>
                </div>
            </div>
        `;
    }

    _renderTypeFormPanel(): TemplateResult {
        const namespaces = Array.isArray(this._namespaces.items) ? this._namespaces.items : [];
        return html`
            <div class="panel">
                <div class="panel-header">
                    <span class="panel-title">
                        <button
                            class="btn btn-soft panel-back"
                            type="button"
                            title=${this.t('templates_page.back_to_types')}
                            aria-label=${this.t('templates_page.back_to_types')}
                            @click=${this._resetTypeDraft}
                        >
                            <platform-icon name="chevron-left" size="18"></platform-icon>
                        </button>
                        <platform-icon name="list" size="18"></platform-icon>
                        ${this.t('templates_page.types_section')}
                    </span>
                    <span class="actions-row" style="flex-wrap: nowrap; align-items: center;">
                        <button
                            class="btn btn-soft"
                            type="button"
                            @click=${this._resetTypeDraft}
                        >
                            ${this.t('templates_page.btn_cancel')}
                        </button>
                    </span>
                </div>
                <crm-entity-type-editor
                    .typeDraft=${this._typeDraft}
                    .schemaOptions=${this._schemaOptions}
                    .namespaces=${namespaces}
                    .entityTypeCatalogRows=${this._templateDetailTypeCatalogRows()}
                    .parentTypeOptions=${this._getParentTypeOptions()}
                    editingTypeId=${this._editingTypeId}
                    ?savingType=${this._savingType}
                    ?showNamespaces=${true}
                    .compactChrome=${true}
                    @draft-changed=${this._onTypeDraftChanged}
                    @schema-rows-changed=${this._onSchemaRowsFromEditor}
                    @namespace-toggled=${this._onNamespaceToggledFromEditor}
                    @cancel=${this._resetTypeDraft}
                    @submit=${this._onUpsertType}
                ></crm-entity-type-editor>
            </div>
        `;
    }
}

customElements.define('crm-templates-page', CRMTemplatesPage);
