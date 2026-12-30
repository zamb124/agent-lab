/**
 * flows-flow-property-panel — лимиты flow и профиль речи (уровень flow / ветки).
 *
 * Показывается в правом столбе по кнопке в сайдбаре (`flows-node-types-sidebar`).
 * Не привязана к выбранной ноде.
 */

import '@platform/lib/components/platform-price-chip.js';
import { companyQuotes, rateBadge, speechRate } from '@platform/lib/utils/company-prices.js';
import { speechModels, speechProviders, synthesisFormats, synthesisRates, synthesisVoices } from '@platform/lib/voice/speech-options.js';
import { inspectorPanelStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';
import { renderLoadError } from '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-icon.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import { isPlainObject } from '../../_helpers/flows-resolvers.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

type SpeechBlockName = 'stt' | 'tts' | 'vad';
type SpeechScope = 'flow' | 'branch';
type SpeechChange = (event: CustomEvent) => void;

const VAD_THRESHOLD_OPTS = Object.freeze(
    Array.from({ length: 21 }, (_, i) => (i * 0.05).toFixed(2)),
);

function requireStringIds(value: unknown, label: string): string[] {
    if (!Array.isArray(value)) {
        throw new Error(`flows-flow-property-panel: ${label} must be a list`);
    }
    const ids: string[] = [];
    for (const item of value) {
        if (typeof item !== 'string') {
            throw new Error(`flows-flow-property-panel: ${label} id must be a string`);
        }
        ids.push(item);
    }
    return ids;
}

function optionalStringIds(value: unknown, label: string): string[] {
    if (!Array.isArray(value)) return [];
    return requireStringIds(value, label);
}

function requireNumberIds(value: unknown, label: string): number[] {
    if (!Array.isArray(value)) {
        throw new Error(`flows-flow-property-panel: ${label} must be a list`);
    }
    const ids: number[] = [];
    for (const item of value) {
        if (typeof item !== 'number' || !Number.isFinite(item)) {
            throw new Error(`flows-flow-property-panel: ${label} id must be a number`);
        }
        ids.push(item);
    }
    return ids;
}

function optionalNumberIds(value: unknown, label: string): number[] {
    if (!Array.isArray(value)) return [];
    return requireNumberIds(value, label);
}

function readFlowConfig(state: unknown): Record<string, unknown> | null {
    if (!isPlainObject(state) || !isPlainObject(state.flowConfig)) return null;
    return state.flowConfig;
}

function requireFlowConfig(state: unknown): Record<string, unknown> {
    const flowConfig = readFlowConfig(state);
    if (flowConfig === null) {
        throw new Error('flows-flow-property-panel: flowConfig required');
    }
    return flowConfig;
}

function copyBranchMap(flowConfig: Record<string, unknown>): Record<string, unknown> {
    if (!isPlainObject(flowConfig.branches)) return {};
    return { ...flowConfig.branches };
}

export class FlowsFlowPropertyPanel extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        flowId: { type: String },
        branchId: { type: String },
    }
    declare flowId: string;
    declare branchId: string;

    static override styles: CSSResultGroup = [PlatformElement.styles, inspectorPanelStyles];
    private _editor: ControllerFor<'flows/editor'>;
    private _voiceCatalog: OpController;
    private readonly session = this.select(s => s.auth);
    private readonly prices = this.useOp('frontend/billing_quotes');

    private _speechBadge(kind: string, provider: string) {
        const snapshot = companyQuotes(this.session.value, this.prices.lastResult);
        return snapshot ? rateBadge(speechRate(snapshot, kind, provider), this.platformLocale,
            key => this.t(key, null, 'billing')) : undefined;
    }

    constructor() {
        super();
        this.flowId = '';
        this.branchId = 'base';
        this._editor = this.useOp('flows/editor');
        this._voiceCatalog = this.useOp('flows/voice_providers_catalog_load');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this._loadCatalog();
    }

    private async _loadCatalog() {
        await this._voiceCatalog.run({});
    }

    private _close() {
        this.emit('close', {});
    }

    /**
     * @param {Record<string, unknown>|null|undefined} prevSpeech
     * @param {'stt'|'tts'|'vad'} block
     * @param {string} field
     * @param {unknown} value — null удаляет поле
     */
    _mergeSpeechBlock(prevSpeech: unknown, block: SpeechBlockName, field: string, value: unknown) {
        const speech = isPlainObject(prevSpeech) ? { ...prevSpeech } : {};
        const previous = speech[block];
        const prevBlock = isPlainObject(previous) ? { ...previous } : {};
        const nextBlock = { ...prevBlock };
        if (field === 'provider' && value !== prevBlock.provider) {
            delete nextBlock.model;
            delete nextBlock.voice;
            delete nextBlock.sample_rate;
            delete nextBlock.response_format;
        }
        if (field === 'model' && value !== prevBlock.model) delete nextBlock.voice;
        if (value === null || value === undefined || value === '') {
            delete nextBlock[field];
        } else {
            nextBlock[field] = value;
        }
        if (Object.keys(nextBlock).length === 0) {
            delete speech[block];
        } else {
            speech[block] = nextBlock;
        }
        return Object.keys(speech).length === 0 ? null : speech;
    }

    _commitFlowSpeech(block: SpeechBlockName, field: string, value: unknown) {
        const flowConfig = requireFlowConfig(this._editor.state);
        const prev = isPlainObject(flowConfig.speech) ? flowConfig.speech : null;
        const next = this._mergeSpeechBlock(prev, block, field, value);
        this._editor.patchFlowConfig({ patch: { speech: next } });
    }

    _commitBranchSpeech(branchKey: string, block: SpeechBlockName, field: string, value: unknown) {
        const flowConfig = requireFlowConfig(this._editor.state);
        const branches = copyBranchMap(flowConfig);
        const rawBranch = branches[branchKey];
        if (!isPlainObject(rawBranch)) {
            throw new Error('flows-flow-property-panel: branch config missing for speech patch');
        }
        const prevBranch: Record<string, unknown> = { ...rawBranch };
        const prevSpeech = isPlainObject(prevBranch.speech) ? prevBranch.speech : null;
        const nextSpeech = this._mergeSpeechBlock(prevSpeech, block, field, value);
        if (nextSpeech === null) {
            delete prevBranch.speech;
        } else {
            prevBranch.speech = nextSpeech;
        }
        branches[branchKey] = prevBranch;
        this._editor.patchFlowConfig({ patch: { branches } });
    }

    _clearFlowSpeech() {
        this._editor.patchFlowConfig({ patch: { speech: null } });
    }

    _clearBranchSpeech(branchKey: string) {
        const flowConfig = requireFlowConfig(this._editor.state);
        const branches = copyBranchMap(flowConfig);
        const rawBranch = branches[branchKey];
        if (!isPlainObject(rawBranch)) {
            throw new Error('flows-flow-property-panel: branch config missing for speech clear');
        }
        const prevBranch: Record<string, unknown> = { ...rawBranch };
        delete prevBranch.speech;
        branches[branchKey] = prevBranch;
        this._editor.patchFlowConfig({ patch: { branches } });
    }

    _enumChangeString(e: CustomEvent, ctx: string) {
        const d = e.detail;
        if (!isPlainObject(d)) {
            throw new Error(`${ctx}: change detail object required`);
        }
        if (!('value' in d)) {
            throw new Error(`${ctx}: detail.value required`);
        }
        const raw = d.value;
        if (typeof raw !== 'string') {
            throw new Error(`${ctx}: detail.value must be string`);
        }
        return raw;
    }

    _renderModelSelect(
        kind: string,
        provider: string,
        catalog: unknown,
        currentModel: unknown,
        onPick: SpeechChange,
        emptyLabelKey: string,
        hintKey = '',
    ) {
        const opts = speechModels(catalog, kind, provider);
        const cur = typeof currentModel === 'string' ? currentModel : '';
        const unavailable = cur !== '' && !opts.includes(cur);
        if (opts.length === 0 && !cur) return html`<p role="status">${this.t('property_panel.speech_no_models')}</p>`;
        const values = [
            { value: '', label: this.t(emptyLabelKey) },
            ...(unavailable ? [{ value: cur, label: cur }] : []),
            ...opts.map((id) => ({ value: id, label: id })),
        ].map(option => ({ ...option, badge: this._speechBadge(kind, provider) }));
        return html`
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t('property_panel.speech_field_model')}
                .hint=${hintKey ? this.t(hintKey) : ''}
                .value=${cur}
                .config=${{ values }}
                @change=${onPick}
            ></platform-field>
            ${unavailable ? html`<p role="alert">${this.t('property_panel.speech_missing_model')}</p>` : nothing}
        `;
    }

    /** @param {unknown} catalog */
    _speechLanguageIds(catalog: unknown) {
        if (!isPlainObject(catalog)) return [];
        return optionalStringIds(catalog.speech_language_ids, 'speech_language_ids');
    }

    /** @param {unknown} catalog */
    _vadSampleRateInts(catalog: unknown) {
        if (!isPlainObject(catalog)) return [];
        return optionalNumberIds(catalog.vad_sample_rate_ids, 'vad_sample_rate_ids');
    }

    /** @param {unknown} catalog */
    _vadProviderIds(catalog: unknown) {
        if (!isPlainObject(catalog)) return [];
        return optionalStringIds(catalog.vad_provider_ids, 'vad_provider_ids');
    }

    _mergeStringOption(sortedBase: readonly string[], current: unknown) {
        if (typeof current !== 'string' || current === '') return [...sortedBase];
        const base = [...sortedBase];
        if (base.includes(current)) return base.sort();
        base.push(current);
        return base.sort();
    }

    _mergeIntOption(sortedBase: readonly number[], current: unknown) {
        const base = [...sortedBase];
        if (typeof current !== 'number' || !Number.isFinite(current)) return base.sort((a, b) => a - b);
        if (base.includes(current)) return base.sort((a, b) => a - b);
        base.push(current);
        return base.sort((a, b) => a - b);
    }

    _mergeThresholdOpts(currentNum: unknown) {
        const cur =
            typeof currentNum === 'number' && Number.isFinite(currentNum)
                ? currentNum.toFixed(2)
                : '';
        const opts = [...VAD_THRESHOLD_OPTS];
        if (cur !== '' && !opts.includes(cur)) {
            opts.push(cur);
            opts.sort((a, b) => Number(a) - Number(b));
        }
        return { opts, cur };
    }

    _renderSpeechStringSelect(
        labelKey: string,
        sortedIds: readonly string[],
        currentStr: unknown,
        emptyLabelKey: string,
        onChange: SpeechChange,
        hintKey = '',
    ) {
        const cur = typeof currentStr === 'string' ? currentStr : '';
        const ids = this._mergeStringOption(sortedIds, cur);
        if (ids.length === 0) return '';
        const values = [{ value: '', label: this.t(emptyLabelKey) }, ...ids.map((id) => ({ value: id, label: id }))];
        return html`
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t(labelKey)}
                .hint=${hintKey ? this.t(hintKey) : ''}
                .value=${cur}
                .config=${{ values }}
                @change=${onChange}
            ></platform-field>
        `;
    }

    _renderSpeechIntSelect(
        labelKey: string,
        sortedInts: readonly number[],
        currentNum: unknown,
        emptyLabelKey: string,
        onChange: SpeechChange,
        hintKey = '',
    ) {
        const ints = this._mergeIntOption(sortedInts, typeof currentNum === 'number' ? currentNum : NaN);
        if (ints.length === 0) return '';
        const curStr =
            typeof currentNum === 'number' && Number.isFinite(currentNum) ? String(currentNum) : '';
        const values = [
            { value: '', label: this.t(emptyLabelKey) },
            ...ints.map((n) => ({ value: String(n), label: String(n) })),
        ];
        return html`
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t(labelKey)}
                .hint=${hintKey ? this.t(hintKey) : ''}
                .value=${curStr}
                .config=${{ values }}
                @change=${onChange}
            ></platform-field>
        `;
    }

    _renderVadThresholdSelect(emptyLabelKey: string, currentNum: unknown, onChange: SpeechChange, hintKey = '') {
        const { opts, cur } = this._mergeThresholdOpts(
            typeof currentNum === 'number' ? currentNum : NaN,
        );
        const values = [
            { value: '', label: this.t(emptyLabelKey) },
            ...opts.map((v) => ({ value: v, label: v })),
        ];
        return html`
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t('property_panel.speech_field_vad_threshold')}
                .hint=${hintKey ? this.t(hintKey) : ''}
                .value=${cur}
                .config=${{ values }}
                @change=${onChange}
            ></platform-field>
        `;
    }

    /**
     * @param {'flow'|'branch'} scope
     * @param {string} [branchKey]
     */
    _speechHandlers(scope: SpeechScope, branchKey?: string) {
        const commit =
            scope === 'flow'
                ? (block: SpeechBlockName, field: string, value: unknown) => this._commitFlowSpeech(block, field, value)
                : (block: SpeechBlockName, field: string, value: unknown) => {
                    if (typeof branchKey !== 'string' || branchKey.length === 0) {
                        throw new Error('flows-flow-property-panel: branch key required');
                    }
                    this._commitBranchSpeech(branchKey, block, field, value);
                };
        return {
            provider: (block: SpeechBlockName) => (e: CustomEvent) => {
                const raw = this._enumChangeString(e, `speech provider (${block})`);
                const trimmed = raw.trim();
                commit(block, 'provider', trimmed === '' ? null : trimmed);
            },
            modelSelect: (block: SpeechBlockName) => (e: CustomEvent) => {
                const raw = this._enumChangeString(e, `speech model (${block})`);
                const trimmed = raw.trim();
                commit(block, 'model', trimmed === '' ? null : trimmed);
            },
            enumSelect: (block: SpeechBlockName, field: string) => (e: CustomEvent) => {
                const raw = this._enumChangeString(e, `speech ${block}.${field}`);
                const trimmed = raw.trim();
                commit(block, field, trimmed === '' ? null : trimmed);
            },
            intSelect: (block: SpeechBlockName, field: string) => (e: CustomEvent) => {
                const raw = this._enumChangeString(e, `speech int ${block}.${field}`);
                const trimmed = raw.trim();
                if (trimmed === '') {
                    commit(block, field, null);
                    return;
                }
                const n = parseInt(trimmed, 10);
                if (!Number.isFinite(n)) {
                    this.toast('flows:property_panel.speech_invalid_number', { type: 'error' });
                    return;
                }
                commit(block, field, n);
            },
            vadThresholdSelect: () => (e: CustomEvent) => {
                const raw = this._enumChangeString(e, 'speech vad.threshold');
                const trimmed = raw.trim();
                if (trimmed === '') {
                    commit('vad', 'threshold', null);
                    return;
                }
                const n = Number(trimmed);
                if (!Number.isFinite(n)) {
                    this.toast('flows:property_panel.speech_invalid_number', { type: 'error' });
                    return;
                }
                commit('vad', 'threshold', n);
            },
            responseFormat: (block: SpeechBlockName) => (e: CustomEvent) => {
                const raw = this._enumChangeString(e, `speech ${block}.response_format`);
                const trimmed = raw.trim();
                commit(block, 'response_format', trimmed === '' ? null : trimmed);
            },
            vadProvider: (block: SpeechBlockName) => (e: CustomEvent) => {
                const raw = this._enumChangeString(e, `speech ${block}.provider`);
                const trimmed = raw.trim();
                commit(block, 'provider', trimmed === '' ? null : trimmed);
            },
        };
    }

    _renderProfile(catalog: Record<string, unknown>, speech: Record<string, unknown>, branchKey?: string, inherited: Record<string, unknown> = {}) {
        const stt = isPlainObject(speech.stt) ? speech.stt : {};
        const tts = isPlainObject(speech.tts) ? speech.tts : {};
        const vad = isPlainObject(speech.vad) ? speech.vad : {};
        const provOpts = speechProviders(catalog);
        const parentStt = isPlainObject(inherited.stt) ? inherited.stt : {};
        const parentTts = isPlainObject(inherited.tts) ? inherited.tts : {};
        const parentVad = isPlainObject(inherited.vad) ? inherited.vad : {};
        const langOpts = this._speechLanguageIds(catalog);
        const sttProv = typeof stt.provider === 'string' ? stt.provider : '';
        const ttsProv = typeof tts.provider === 'string' ? tts.provider : '';
        const vadProv = typeof vad.provider === 'string' ? vad.provider : '';
        const vadSource = vadProv || (typeof parentVad.provider === 'string' ? parentVad.provider : '');
        const sttModel = typeof stt.model === 'string' ? stt.model : '';
        const ttsModel = typeof tts.model === 'string' ? tts.model : '';
        const sttSource = sttProv || (typeof parentStt.provider === 'string' ? parentStt.provider : '');
        const ttsSource = ttsProv || (typeof parentTts.provider === 'string' ? parentTts.provider : '');
        const rfOpts = synthesisFormats(catalog, ttsSource);
        const voiceOpts = synthesisVoices(catalog, ttsSource, ttsModel || (ttsSource === parentTts.provider ? parentTts.model : ''));
        const ttsSrOpts = synthesisRates(catalog);
        const vadSrOpts = this._vadSampleRateInts(catalog);
        const vadProvOpts = this._vadProviderIds(catalog);
        const h = branchKey === undefined ? this._speechHandlers('flow') : this._speechHandlers('branch', branchKey);
        const inherit = branchKey === undefined
            ? 'property_panel.speech_option_inherit_empty'
            : 'property_panel.speech_option_inherit_flow';
        const options = (ids: string[]) => [
            { value: '', label: this.t(inherit) },
            ...ids.map(id => ({ value: id, label: id })),
        ];
        const providers = (kind: string, parent: Record<string, unknown>, ids: string[]) => options(ids).map(item => ({
            ...item, badge: this._speechBadge(kind, item.value || (typeof parent.provider === 'string' ? parent.provider : '')),
        }));
        const ttsRfStr = typeof tts.response_format === 'string' ? tts.response_format : '';
        return html`
            <h4>${this.t('property_panel.speech_section_stt')}<platform-price-chip action="stt" .provider=${sttSource}></platform-price-chip></h4>
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t('property_panel.speech_field_provider')}
                .hint=${this.t('property_panel.speech_stt_provider_hint')}
                .value=${sttProv}
                .config=${{ values: providers('stt', parentStt, provOpts) }}
                @change=${h.provider('stt')}
            ></platform-field>
            ${sttSource || sttModel
                ? this._renderModelSelect(
                      'stt',
                      sttSource,
                      catalog,
                      sttModel,
                      h.modelSelect('stt'),
                      inherit,
                      'property_panel.speech_stt_model_hint',
                  )
                : nothing}
            ${this._renderSpeechStringSelect(
                'property_panel.speech_field_language',
                langOpts,
                typeof stt.language === 'string' ? stt.language : '',
                inherit,
                h.enumSelect('stt', 'language'),
                'property_panel.speech_stt_language_hint',
            )}

            <h4>${this.t('property_panel.speech_section_tts')}<platform-price-chip action="tts" .provider=${ttsSource}></platform-price-chip></h4>
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t('property_panel.speech_field_provider')}
                .hint=${this.t('property_panel.speech_tts_provider_hint')}
                .value=${ttsProv}
                .config=${{ values: providers('tts', parentTts, provOpts) }}
                @change=${h.provider('tts')}
            ></platform-field>
            ${ttsSource || ttsModel
                ? this._renderModelSelect(
                      'tts',
                      ttsSource,
                      catalog,
                      ttsModel,
                      h.modelSelect('tts'),
                      inherit,
                      'property_panel.speech_tts_model_hint',
                  )
                : nothing}
            ${voiceOpts.length > 0 || tts.voice
                ? this._renderSpeechStringSelect(
                      'property_panel.speech_field_voice',
                      voiceOpts,
                      typeof tts.voice === 'string' ? tts.voice : '',
                      inherit,
                      h.enumSelect('tts', 'voice'),
                      'property_panel.speech_tts_voice_hint',
                  )
                : nothing}
            ${ttsSource && typeof tts.voice === 'string' && tts.voice && !voiceOpts.includes(tts.voice)
                ? html`<p role="alert">${this.t('property_panel.speech_missing_voice')}</p>`
                : nothing}
            ${this._renderSpeechStringSelect(
                'property_panel.speech_field_language',
                langOpts,
                typeof tts.language === 'string' ? tts.language : '',
                inherit,
                h.enumSelect('tts', 'language'),
                'property_panel.speech_tts_language_hint',
            )}
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t('property_panel.speech_field_response_format')}
                .hint=${this.t('property_panel.speech_response_format_hint')}
                .value=${ttsRfStr}
                .config=${{ values: options(rfOpts) }}
                @change=${h.responseFormat('tts')}
            ></platform-field>
            ${this._renderSpeechIntSelect(
                'property_panel.speech_field_sample_rate',
                ttsSrOpts,
                typeof tts.sample_rate === 'number' ? tts.sample_rate : NaN,
                inherit,
                h.intSelect('tts', 'sample_rate'),
                'property_panel.speech_tts_sample_rate_hint',
            )}

            <h4>${this.t('property_panel.speech_section_vad')}<platform-price-chip action="vad" .provider=${vadSource}></platform-price-chip></h4>
            <platform-field
                mode="edit"
                type="enum"
                .label=${this.t('property_panel.speech_field_provider')}
                .hint=${this.t('property_panel.speech_vad_provider_hint')}
                .value=${vadProv}
                .config=${{ values: providers('vad', parentVad, vadProvOpts) }}
                @change=${h.vadProvider('vad')}
            ></platform-field>
            ${this._renderSpeechIntSelect(
                'property_panel.speech_field_sample_rate',
                vadSrOpts,
                typeof vad.sample_rate === 'number' ? vad.sample_rate : NaN,
                inherit,
                h.intSelect('vad', 'sample_rate'),
                'property_panel.speech_vad_sample_rate_hint',
            )}
            ${this._renderVadThresholdSelect(
                inherit,
                typeof vad.threshold === 'number' ? vad.threshold : NaN,
                h.vadThresholdSelect(),
                'property_panel.speech_vad_threshold_hint',
            )}
            <platform-button variant="ghost" density="compact" @click=${() => branchKey === undefined ? this._clearFlowSpeech() : this._clearBranchSpeech(branchKey)}>
                ${this.t(branchKey === undefined ? 'property_panel.speech_clear_flow' : 'property_panel.speech_clear_branch')}
            </platform-button>
        `;
    }

    _renderSpeechSettings() {
        const catalog = this._voiceCatalog.lastResult;
        const fc = readFlowConfig(this._editor.state);
        const flowSpeech = fc !== null && isPlainObject(fc.speech) ? fc.speech : {};
        const branchKey = typeof this.branchId === 'string' && this.branchId !== '' ? this.branchId : 'base';
        let branchSpeech: Record<string, unknown> = {};
        if (branchKey !== 'base' && fc !== null && isPlainObject(fc.branches)) {
            const branch = fc.branches[branchKey];
            if (isPlainObject(branch) && isPlainObject(branch.speech)) branchSpeech = branch.speech;
        }
        return html`
            <section>
                <h3>${this.t('property_panel.speech_title')}</h3>
                <p>${this.t('property_panel.speech_hint')}</p>
                ${this._voiceCatalog.error
                    ? renderLoadError(this.t('property_panel.speech_catalog_error'), this.t('flows_sidebar.retry'), this._loadCatalog)
                    : isPlainObject(catalog)
                        ? this._renderProfile(catalog, flowSpeech)
                        : html`<p role="status">${this.t('property_panel.speech_catalog_pending')}</p>`}
            </section>
            ${!this._voiceCatalog.error && isPlainObject(catalog) && branchKey !== 'base' ? html`
                <section>
                    <h3>${this.t('property_panel.speech_branch_title')}</h3>
                    <p>${this.t('property_panel.speech_branch_hint')}</p>
                    ${this._renderProfile(catalog, branchSpeech, branchKey, flowSpeech)}
                </section>` : nothing}
        `;
    }

    _onFlowTimeout(e: CustomEvent) {
        const detail = e.detail;
        if (!isPlainObject(detail) || !('value' in detail)) {
            throw new Error('flows-flow-property-panel: flow_timeout detail.value');
        }
        const val = detail.value;
        if (val === null) {
            this._editor.patchFlowConfig({ patch: { timeout: null } });
            return;
        }
        if (typeof val !== 'number' || !Number.isFinite(val)) {
            throw new Error('flows-flow-property-panel: flow_timeout detail.value number|null');
        }
        const n = Math.floor(val);
        if (n < 1) return;
        const clamped = Math.min(n, 3600);
        this._editor.patchFlowConfig({ patch: { timeout: clamped } });
    }

    override render(): TemplateResult {
        if (!this.flowId) {
            return html``;
        }
        const fc = readFlowConfig(this._editor.state);
        const timeoutVal =
            fc !== null && typeof fc.timeout === 'number' && Number.isFinite(fc.timeout)
                ? fc.timeout
                : null;
        return html`
            <aside class="content-panel" aria-labelledby="settings-title">
                <header class="content-panel-head">
                    <h2 id="settings-title">${this.t('flow_property_panel.card_title')}</h2>
                    <platform-button variant="ghost" icon-only density="compact" data-action="close-settings"
                        aria-label=${this.t('floating_panel.close')} @click=${this._close}>
                        <platform-icon name="close" size="16"></platform-icon>
                    </platform-button>
                </header>
                <div class="content-panel-body">
                    <section>
                        <h3>${this.t('property_panel.flow_settings_title')}</h3>
                        <platform-field
                            mode="edit"
                            type="integer"
                            .label=${this.t('property_panel.flow_timeout_seconds')}
                            .hint=${this.t('property_panel.flow_timeout_hint')}
                            .value=${timeoutVal}
                            @change=${this._onFlowTimeout}
                        ></platform-field>
                    </section>
                    ${this._renderSpeechSettings()}
                </div>
            </aside>
        `;
    }
}

customElements.define('flows-flow-property-panel', FlowsFlowPropertyPanel);
