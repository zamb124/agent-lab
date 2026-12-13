/**
 * flows-flow-create-modal — мастер создания flow.
 *
 * Шаг 1: выбор шаблона (preset с нуля или bundle из Магазина).
 *   - Пресеты «Создать с нуля»: react / graph / multi / code / external.
 *     Каждый пресет генерирует минимальную конфигурацию flow с
 *     соответствующей entry-нодой.
 *   - Магазин: список из `useOp('flows/flow_store_bundles')`.
 *   - Поиск фильтрует обе секции одновременно.
 *
 * Шаг 2: ввод flow_id / name / description (для пресетов) или подтверждение
 *   установки (для bundle). Submit:
 *     - preset → useResource('flows/flows').createAndWait(config)
 *     - bundle → useOp('flows/flow_reload_from_bundle').run({
 *         flow_id, bundle_id, name, description })
 *   Затем `this.navigate('flow_editor', { flowId })`.
 */

import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import '@platform/lib/components/flow-ui-assistant-create.js';
import { flowUIText, resolveFlowUILocale } from '@platform/lib/flow-ui/utils/text.js';
import type { AssistantCreateRequest } from '@platform/lib/events/wire/flows.gen.js';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-modal-search-field.js';
import { pickerGridStyles } from '@platform/lib/components/platform-picker-card.js';
import { renderIdentityFields, type IdentityFields } from '@platform/lib/components/form-identity-fields.js';
import '@platform/lib/components/platform-empty-state.js';
import {
    resolveFlowCoverGradient,
    resolveFlowPresetGradient,
} from '../_helpers/flow-cover-gradients.js';
import { glassStyles } from '@platform/lib/styles/shared/glass.styles.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {CSSResultGroup, PropertyDeclarations} from 'lit';

import { FLOW_ID_PATTERN } from '../_helpers/flow-identity.js';

interface FlowIdentity {
    flow_id: string;
    name: string;
    description: string;
}

interface FlowBundle {
    bundle_id: string;
    name: unknown;
    description: unknown;
}

function passThroughNode(name: string) {
    return { node_type: 'code', name, language: 'python', code: 'async def run(args, state):\n    return state\n' };
}

const FLOW_PRESETS = Object.freeze([
    {
        id: 'react',
        titleKey: 'flow_create_modal.preset_react_title',
        descriptionKey: 'flow_create_modal.preset_react_desc',
        icon: 'sparkle',
        defaultIdPrefix: 'react_flow',
        buildConfig: ({ flow_id, name, description }: FlowIdentity) => ({
            flow_id, name, description,
            entry: 'agent',
            nodes: {
                agent: {
                    node_type: 'llm_node',
                    name: 'Agent',
                    prompt: 'You are a helpful AI agent.',
                },
            },
            edges: [],
            variables: {}, tags: ['preset:react'], branches: {}, triggers: {}, resources: {},
        }),
    },
    {
        id: 'graph',
        titleKey: 'flow_create_modal.preset_graph_title',
        descriptionKey: 'flow_create_modal.preset_graph_desc',
        icon: 'workflow',
        defaultIdPrefix: 'graph_flow',
        buildConfig: ({ flow_id, name, description }: FlowIdentity) => ({
            flow_id, name, description,
            entry: 'start',
            nodes: {
                start: passThroughNode('Start'),
                end: passThroughNode('End'),
            },
            edges: [{ from_node: 'start', to_node: 'end' }],
            variables: {}, tags: ['preset:graph'], branches: {}, triggers: {}, resources: {},
        }),
    },
    {
        id: 'multi',
        titleKey: 'flow_create_modal.preset_multi_title',
        descriptionKey: 'flow_create_modal.preset_multi_desc',
        icon: 'agent',
        defaultIdPrefix: 'multi_flow',
        buildConfig: ({ flow_id, name, description }: FlowIdentity) => ({
            flow_id, name, description,
            entry: 'orchestrator',
            nodes: {
                orchestrator: {
                    node_type: 'llm_node',
                    name: 'Orchestrator',
                    prompt: 'You orchestrate sub-flows. Add sub-flow nodes in the editor.',
                },
            },
            edges: [],
            variables: {}, tags: ['preset:multi'], branches: {}, triggers: {}, resources: {},
        }),
    },
    {
        id: 'code',
        titleKey: 'flow_create_modal.preset_code_title',
        descriptionKey: 'flow_create_modal.preset_code_desc',
        icon: 'code',
        defaultIdPrefix: 'code_flow',
        buildConfig: ({ flow_id, name, description }: FlowIdentity) => ({
            flow_id, name, description,
            entry: 'compute',
            nodes: {
                compute: passThroughNode('Compute'),
            },
            edges: [],
            variables: {}, tags: ['preset:code'], branches: {}, triggers: {}, resources: {},
        }),
    },
    {
        id: 'external',
        titleKey: 'flow_create_modal.preset_external_title',
        descriptionKey: 'flow_create_modal.preset_external_desc',
        icon: 'cloud',
        defaultIdPrefix: 'external_flow',
        buildConfig: ({ flow_id, name, description }: FlowIdentity, url: string) => ({
            flow_id, name, description,
            entry: 'remote',
            nodes: {
                remote: { node_type: 'remote_flow', name, url },
            },
            edges: [],
            variables: {}, tags: ['preset:external'], branches: {}, triggers: {}, resources: {},
        }),
    },
]);

type FlowPreset = (typeof FLOW_PRESETS)[number];
type FlowCreateSelection =
    | { kind: 'preset'; preset: FlowPreset }
    | { kind: 'bundle'; bundle: FlowBundle };

function generateFlowId(prefix: string): string {
    return prefix + '_' + Array.from(crypto.getRandomValues(new Uint8Array(12)),
        byte => byte.toString(16).padStart(2, '0')).join('');
}

function bundleTitle(bundle: FlowBundle): string {
    return typeof bundle.name === 'string' && bundle.name !== '' ? bundle.name : bundle.bundle_id;
}

function isFlowBundle(value: unknown): value is FlowBundle {
    return isPlainRecord(value) && typeof value.bundle_id === 'string' && value.bundle_id.length > 0;
}

function storeBundleItems(result: unknown): FlowBundle[] {
    if (Array.isArray(result)) {
        return result.filter(isFlowBundle);
    }
    if (isPlainRecord(result) && Array.isArray(result.items)) {
        return result.items.filter(isFlowBundle);
    }
    return [];
}

export class FlowsFlowCreateModal extends PlatformFormModal {
    static modalKind = 'flows.flow_create';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        _step: { state: true },
        _advanced: { state: true },
        _submitFailed: { state: true },
        _selection: { state: true },
        _query: { state: true },
        _identity: { state: true },
        _endpoint: { state: true },
    };
    declare _step: number;
    declare _advanced: boolean;
    declare _submitFailed: boolean;
    declare _selection: FlowCreateSelection | null;
    declare _query: string;
    declare _identity: IdentityFields;
    declare _endpoint: string;

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        glassStyles,
        pickerGridStyles,
        css`
            :host {
                --modal-width: min(1280px, calc(100vw - 24px));
                --modal-content-inset: 0;
            }
            .section-title {
                font-size: var(--text-base);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: var(--space-2) 0 var(--space-3) 0;
            }
            .section-title:first-child { margin-top: 0; }
            .form {
                display: flex;
                flex-direction: column;
                gap: 0;
            }
            .form .picked {
                display: flex; align-items: center; gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-lg);
                margin-bottom: var(--space-4);
            }
            .form .picked-text { margin-right: auto; display: flex; flex-direction: column; }
            .form .picked-title { font-weight: var(--font-semibold); color: var(--text-primary); }
            .form .picked-sub { font-size: var(--text-xs); color: var(--text-tertiary); }
        `,
    ];
    private readonly _assistant = this.useOp('flows/flow_create_assistant');
    private _flows: ControllerFor<'flows/flows'>;
    private _bundlesOp: ControllerFor<'flows/flow_store_bundles'>;
    private _installOp: ControllerFor<'flows/flow_reload_from_bundle'>;

    constructor() {
        super();
        this._advanced = false;
        this._submitFailed = false;
        this._step = 1;
        this._selection = null;
        this._endpoint = '';
        this._query = '';
        this._identity = { id: '', name: '', description: '' };
        this._flows = this.useResource('flows/flows');
        this._bundlesOp = this.useOp('flows/flow_store_bundles');
        this._installOp = this.useOp('flows/flow_reload_from_bundle');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._ensureStoreBundles();
    }

    _ensureStoreBundles() {
        if (this._bundlesOp.busy) return;
        if (storeBundleItems(this._bundlesOp.lastResult).length > 0) return;
        void this._bundlesOp.run({});
    }

    _matchQuery(text: unknown) {
        if (this._query.length === 0) return true;
        return String(text).toLowerCase().includes(this._query.toLowerCase());
    }

    _filteredPresets() {
        if (this._query.length === 0) return FLOW_PRESETS;
        return FLOW_PRESETS.filter((preset) => {
            const title = this.t(preset.titleKey);
            const desc = this.t(preset.descriptionKey);
            return this._matchQuery(title) || this._matchQuery(desc) || this._matchQuery(preset.id);
        });
    }

    _bundles(): FlowBundle[] {
        return storeBundleItems(this._bundlesOp.lastResult);
    }

    _filteredBundles() {
        const items = this._bundles();
        if (this._query.length === 0) return items;
        return items.filter((bundle) => this._matchQuery(bundle.name) || this._matchQuery(bundle.bundle_id) || this._matchQuery(bundle.description));
    }

    _selectPreset(preset: FlowPreset) {
        this._selection = { kind: 'preset', preset };
        this._identity = {
            id: `${preset.defaultIdPrefix}_${Date.now().toString(36)}`,
            name: this.t(preset.titleKey),
            description: '',
        };
        this._step = 2;
    }

    _selectBundle(bundle: FlowBundle) {
        this._selection = { kind: 'bundle', bundle };
        this._identity = {
            id: bundle.bundle_id === 'director_report' ? generateFlowId('director') : bundle.bundle_id,
            name: bundleTitle(bundle),
            description: typeof bundle.description === 'string' ? bundle.description : '',
        };
        this._advanced = !FLOW_ID_PATTERN.test(bundle.bundle_id);
        this._step = 2;
    }

    _backToStep1() {
        this._advanced = false;
        this._submitFailed = false;
        this._step = 1;
        this._selection = null;
        this._endpoint = '';
    }

    override renderHeader() {
        return html`
            ${this.t('flow_create_modal.title')}
            ${this._step === 1
                ? html`<span class="modal-subtitle">${this.t('flow_create_modal.subtitle')}</span>`
                : nothing}
        `;
    }

    override renderHeaderActions() {
        if (this._step !== 1) return '';
        return html`
            <platform-modal-search-field
                layout="header"
                .value=${this._query}
                placeholder=${this.t('flow_create_modal.search_placeholder')}
                @change=${(e: CustomEvent) => {
                    const v = e.detail.value;
                    if (typeof v !== 'string') {
                        throw new TypeError('flows-flow-create-modal: search expects string detail.value');
                    }
                    this._query = v;
                }}
            ></platform-modal-search-field>
        `;
    }

    override renderBody() {
        if (this._step === 3) return html`<flow-ui-assistant-create
            .createAssistant=${async (payload: AssistantCreateRequest) => {
                this.loading = true;
                try {
                    const result = await this._assistant.run(payload);
                    return result?.flow_id ?? null;
                } finally {
                    this.loading = false;
                }
            }}
            @assistant-edited=${() => { this.isDirty = true; }}
            @assistant-cancel=${() => { this.isDirty = false; this._backToStep1(); }}
            @assistant-created=${(event: CustomEvent<string>) => {
                this.closeAfterSave();
                this.navigate('flow_editor', { flowId: event.detail });
            }}></flow-ui-assistant-create>`;
        if (this._step === 2) return this._renderForm();
        return this._renderCatalog();
    }

    _renderCatalog() {
        const presets = this._filteredPresets();
        const locale = resolveFlowUILocale();
        const title = flowUIText(locale, 'assistant_title');
        const summary = flowUIText(locale, 'assistant_summary');
        const assistant = this._matchQuery(title) || this._matchQuery(summary);
        const matches = this._filteredBundles();
        const featured = matches.filter(item => item.bundle_id === 'director_report');
        const bundles = matches.filter(item => item.bundle_id !== 'director_report');
        const hasStoreSection = this._bundlesOp.busy || this._bundlesOp.error !== null || bundles.length > 0;
        return html`
            <div class="picker-grid">
                ${assistant ? html`<platform-picker-card value="assistant" title=${title} subtitle=${summary}
                    icon="agent" .iconBackground=${resolveFlowCoverGradient('assistant')}
                    @select=${() => { this._step = 3; }}></platform-picker-card>` : nothing}
                ${featured.map(bundle => html`<platform-picker-card value=${bundle.bundle_id}
                    title=${this.t('flow_create_modal.director')} subtitle=${this.t('flow_create_modal.director_hint')}
                    icon="file-text" .iconBackground=${resolveFlowCoverGradient(bundle.bundle_id)}
                    @select=${() => this._selectBundle(bundle)}></platform-picker-card>`)}
                <platform-picker-card value="canvas" data-action="blank-canvas"
                    title=${this.t('flow_create_modal.blank')} subtitle=${this.t('flow_create_modal.blank_hint')}
                    icon="plus" .iconBackground=${resolveFlowCoverGradient('canvas')}
                    @select=${() => {
                        const draftId = generateFlowId('canvas');
                        this.closeAfterSave();
                        this.navigate('flow_canvas', { draftId });
                    }}></platform-picker-card>
            </div>
            ${presets.length ? html`
                <div class="section-title">${this.t('flow_create_modal.section_scratch')}</div>
                <div class="picker-grid">
                    ${presets.map(p => html`<platform-picker-card value=${p.id} title=${this.t(p.titleKey)}
                        subtitle=${this.t(p.descriptionKey)} icon=${p.icon}
                        .iconBackground=${resolveFlowPresetGradient(p.id)}
                        @select=${() => this._selectPreset(p)}></platform-picker-card>`)}
                </div>` : nothing}
            ${!assistant && !matches.length && !presets.length && !hasStoreSection
                ? html`<platform-empty-state icon="search" title=${this.t('flow_create_modal.empty_search')}></platform-empty-state>`
                : nothing}

            ${hasStoreSection ? html`
                <div class="section-title">${this.t('flow_create_modal.section_store')}</div>
                ${this._renderStore(bundles)}
            ` : nothing}
        `;
    }

    _renderStore(bundles: readonly FlowBundle[]) {
        if (this._bundlesOp.busy && bundles.length === 0) {
            return html`<platform-empty-state compact loading title=${this.t('flow_create_modal.store_loading')}></platform-empty-state>`;
        }
        const storeError = this._bundlesOp.error;
        if (typeof storeError === 'string' && storeError.length > 0 && bundles.length === 0) {
            return html`<div class="picker-grid"><platform-empty-state compact
                icon="alert-triangle"
                title=${this.t('flow_create_modal.store_error')}
            >
                <platform-button variant="secondary" @click=${() => this._bundlesOp.run({})}>
                    ${this.t('flows_sidebar.retry')}
                </platform-button>
            </platform-empty-state></div>`;
        }
        return html`
            <div class="picker-grid">
                ${bundles.map((bundle) => html`
                    <platform-picker-card
                        value=${bundle.bundle_id}
                        title=${bundleTitle(bundle)}
                        subtitle=${typeof bundle.description === 'string' ? bundle.description : bundle.bundle_id}
                        icon="box"
                        .iconBackground=${resolveFlowCoverGradient(bundle.bundle_id)}
                        @select=${() => this._selectBundle(bundle)}
                    >
                    </platform-picker-card>
                `)}
            </div>
        `;
    }

    _renderForm() {
        const validId = FLOW_ID_PATTERN.test(this._identity.id);
        const sel = this._selection;
        if (!sel) throw new Error('flows: a template is required before naming an agent');
        const pickedTitle = sel.kind === 'preset'
            ? this.t(sel.preset.titleKey)
            : bundleTitle(sel.bundle);
        const pickedSub = sel.kind === 'bundle'
            ? this.t('flow_create_modal.picked_bundle')
            : this.t('flow_create_modal.picked_preset');
        return html`
            <div class="form">
                <div class="picked glass-subtle">
                    <div class="picked-text">
                        <div class="picked-title">${pickedTitle}</div>
                        <div class="picked-sub">${pickedSub}</div>
                    </div>
                    <platform-button variant="ghost" density="compact" ?disabled=${this.loading} @click=${this._backToStep1}>
                        <platform-icon name="arrow-left" size="16"></platform-icon>
                        ${this.t('flow_create_modal.action_return')}
                    </platform-button>
                </div>
                ${this._needsEndpoint ? html`
                    <platform-field data-field="endpoint" mode="edit" type="string" input-type="url" required
                        .label=${this.t('flow_create_modal.endpoint')}
                        .hint=${this.t('flow_create_modal.endpoint_hint')}
                        .placeholder=${'https://api.example.com/a2a'}
                        .value=${this._endpoint}
                        .error=${this._endpoint && !this._validEndpoint ? this.t('flow_create_modal.endpoint_error') : ''}
                        ?disabled=${this.loading}
                        @change=${(event: CustomEvent<{ value: string }>) => {
                            this._endpoint = event.detail.value;
                            this._submitFailed = false;
                            this.isDirty = true;
                        }}
                    ></platform-field>` : nothing}
                ${renderIdentityFields({
                    value: this._identity,
                    labels: {
                        name: this.t('flow_create_modal.field_name'),
                        description: this.t('flow_create_modal.field_description'),
                        id: this.t('flow_create_modal.field_flow_id'),
                    },
                    toggleLabel: this.t('flow_create_modal.advanced'),
                    idHint: this.t('flow_create_modal.id_hint'),
                    nameError: this._identity.name.trim() ? '' : this.t('flow_create_modal.name_required'),
                    idError: validId ? '' : this.t('flow_create_modal.err_flow_id_pattern'),
                    submitError: this._submitFailed ? this.t('flow_create_modal.submit_failed') : '',
                    disabled: this.loading,
                    expanded: this._advanced,
                    onToggle: () => { this._advanced = !this._advanced; },
                    onField: (key, value) => {
                        this._identity = { ...this._identity, [key]: value };
                        this._submitFailed = false;
                        this.isDirty = true;
                    },
                })}
            </div>
        `;
    }

    private get _needsEndpoint() {
        return this._selection?.kind === 'preset' && this._selection.preset.id === 'external';
    }

    private get _validEndpoint() {
        if (!this._needsEndpoint) return true;
        const input = this._endpoint.trim();
        if (!URL.canParse(input)) return false;
        const url = new URL(input);
        return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.hash;
    }

    override renderFooter() {
        if (this._step === 3) return html``;
        if (this._step === 1) return super.renderFooter();
        const validId = FLOW_ID_PATTERN.test(this._identity.id);
        const valid = validId && this._validEndpoint && this._identity.name.trim().length > 0 && !this._flows.createInFlight && !this._installOp.busy;
        const isBundle = this._selection !== null && this._selection.kind === 'bundle';
        return this.renderSubmitFooter({
            label: isBundle ? this.t('flow_create_modal.action_install') : this.t('common.action_create'),
            cancelLabel: this.t('common.action_cancel'),
            disabled: !valid,
            busy: this.loading,
            submit: this._onSubmit,
        });
    }

    override async _onSubmit() {
        if (this.loading || this._flows.createInFlight || this._installOp.busy) return;
        const sel = this._selection;
        if (!sel) return;
        const flow_id = this._identity.id.trim();
        const name = this._identity.name.trim();
        if (!name || !this._validEndpoint || !FLOW_ID_PATTERN.test(this._identity.id)) return;
        this.loading = true;
        this._submitFailed = false;
        try {
            const identity = { flow_id, name, description: this._identity.description };
            let id: unknown;
            if (sel.kind === 'preset') {
                id = await this._flows.createAndWait(sel.preset.buildConfig(identity, this._endpoint.trim()));
            } else {
                const result = await this._installOp.run({ ...identity, bundle_id: sel.bundle.bundle_id });
                id = result === null ? null : result.flow_id;
            }
            if (id === null) {
                this._submitFailed = true;
                return;
            }
            if (typeof id !== 'string' || !id) throw new Error('flows: created agent id required');
            if (!this.open || !this.isConnected) return;
            this.closeAfterSave();
            this.navigate('flow_editor', { flowId: id });
        } finally {
            this.loading = false;
        }
    }
}

customElements.define('flows-flow-create-modal', FlowsFlowCreateModal);
registerModalKind(FlowsFlowCreateModal.modalKind, 'flows-flow-create-modal');
