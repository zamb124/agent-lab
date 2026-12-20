/**
 * Провайдеры речи компании — две вкладки:
 *   • «Провайдеры» — per-company override STT/TTS
 *   • «Произношение» — правила подмены слов перед TTS
 */
import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/glass-button.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-switch.js';
import '@platform/lib/components/platform-help-hint.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { AuthState } from '@platform/lib/events/reducers/auth.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

interface SecretsDraft {
    api_key: string;
    folder_id: string;
    client_id: string;
    client_secret: string;
    scope: string;
}

interface ProviderDraft {
    provider: string;
    model: string;
    voice: string;
    language: string;
    sample_rate: string;
    threshold: string;
    response_format: string;
    secrets: SecretsDraft;
}

interface RuleDraft {
    kind: string;
    pattern: string;
    replacement: string;
    language: string;
    case_sensitive: boolean;
    word_boundary: boolean;
    enabled: boolean;
    note: string;
}

interface PronunciationTestResult {
    original: string;
    transformed: string;
    changed: boolean;
}

// ─── Voice providers constants ────────────────────────────────────────────────
const KINDS = ['stt', 'tts'];
const STT_TTS_UI = ['litserve', 'cloud_ru', 'yandex', 'sber'];
const RESPONSE_FORMATS = ['', 'wav', 'mp3', 'ogg', 'pcm', 'lpcm'];

function _emptySecretsDraft(): SecretsDraft {
    return { api_key: '', folder_id: '', client_id: '', client_secret: '', scope: '' };
}

function _emptyProviderDraft(): ProviderDraft {
    return {
        provider: '', model: '', voice: '', language: '',
        sample_rate: '', threshold: '', response_format: '',
        secrets: _emptySecretsDraft(),
    };
}

function _trimOrEmpty(v: unknown) {
    if (typeof v !== 'string') return '';
    return v.trim();
}

function _needsModel(provider: string) {
    return provider === 'litserve' || provider === 'cloud_ru'
        || provider === 'yandex' || provider === 'sber';
}

function _needsCredentials(provider: string) {
    return provider === 'cloud_ru' || provider === 'yandex' || provider === 'sber';
}

function _itemToDraft(item: unknown): ProviderDraft {
    if (!isPlainRecord(item)) return _emptyProviderDraft();
    const secrets = _emptySecretsDraft();
    const sm = item.secrets_meta;
    if (isPlainRecord(sm)) {
        if (typeof sm.folder_id === 'string') secrets.folder_id = sm.folder_id;
        if (typeof sm.client_id === 'string') secrets.client_id = sm.client_id;
        if (typeof sm.scope === 'string') secrets.scope = sm.scope;
    }
    return {
        provider: typeof item.provider === 'string' ? item.provider : '',
        model:    typeof item.model === 'string' ? item.model : '',
        voice:    typeof item.voice === 'string' ? item.voice : '',
        language: typeof item.language === 'string' ? item.language : '',
        sample_rate:     typeof item.sample_rate === 'number' ? String(item.sample_rate) : '',
        threshold:       typeof item.threshold === 'number' ? String(item.threshold) : '',
        response_format: typeof item.response_format === 'string' ? item.response_format : '',
        secrets,
    };
}

// ─── Pronunciation constants ──────────────────────────────────────────────────
const KIND_OPTIONS = [
    { value: 'alias',  label: 'Алиас' },
    { value: 'regex',  label: 'Regex' },
    { value: 'stress', label: 'Ударение (+)' },
];

function _providerOptions() {
    const brand = getPlatformBrandBootstrap();
    if (!brand) {
        throw new Error('company-voice-providers: platform brand bootstrap required');
    }
    return [
        { value: 'litserve', label: brand.voiceProductName },
        { value: 'cloud_ru', label: 'Cloud.ru' },
        { value: 'yandex',   label: 'Yandex SpeechKit' },
        { value: 'sber',     label: 'Sber SmartSpeech' },
        { value: 'mock',     label: 'Mock (тесты)' },
    ];
}

const KIND_ICON = { alias: 'edit', regex: 'settings', stress: 'microphone' };
const KIND_CLASS = { alias: 'kind-alias', regex: 'kind-regex', stress: 'kind-stress' };

function kindClass(kind: unknown): string {
    switch (kind) {
        case 'alias':
            return KIND_CLASS.alias;
        case 'regex':
            return KIND_CLASS.regex;
        case 'stress':
            return KIND_CLASS.stress;
        default:
            return 'kind-alias';
    }
}

function kindIcon(kind: unknown): string {
    switch (kind) {
        case 'alias':
            return KIND_ICON.alias;
        case 'regex':
            return KIND_ICON.regex;
        case 'stress':
            return KIND_ICON.stress;
        default:
            return 'edit';
    }
}

function pronunciationTestResult(value: unknown): PronunciationTestResult {
    if (!isPlainRecord(value)
        || typeof value.original !== 'string'
        || typeof value.transformed !== 'string'
        || typeof value.changed !== 'boolean') {
        throw new Error('company-voice-providers: test result required');
    }
    return {
        original: value.original,
        transformed: value.transformed,
        changed: value.changed,
    };
}
function _emptyRuleDraft(): RuleDraft {
    return {
        kind: 'alias', pattern: '', replacement: '',
        language: 'ru', case_sensitive: false,
        word_boundary: true, enabled: true, note: '',
    };
}

// ─── Page ─────────────────────────────────────────────────────────────────────
class FrontendCompanyVoiceProvidersPage extends PlatformPage {
    static i18nNamespace = 'frontend';

    static override styles: CSSResultGroup = [
        css`
            :host { display: block; container: voice / inline-size; }

            /* Вкладки */
            .tabs {
                display: flex;
                gap: 0;
                border-bottom: 2px solid var(--glass-border-subtle);
                margin-bottom: var(--space-5);
            }

            .tab-btn {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-3) var(--space-5);
                background: transparent;
                border: none;
                border-bottom: 2px solid transparent;
                margin-bottom: -2px;
                cursor: pointer;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                transition: color 0.15s, border-color 0.15s;
                border-radius: var(--radius-md) var(--radius-md) 0 0;
            }

            .tab-btn:hover { color: var(--text-primary); }

            .tab-btn.active {
                color: var(--accent);
                border-bottom-color: var(--accent);
                font-weight: var(--font-semibold);
            }

            /* Карточки voice-провайдеров */
            .grid {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-4);
            }

            .card {
                background: var(--glass-solid-strong);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
                padding: var(--space-4);
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }

            .card h3 { margin: 0; color: var(--text-primary); font-size: var(--text-base); }
            .card h4 { margin: 0; color: var(--text-secondary); font-size: var(--text-xs); }

            .hint {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }

            .row {
                display: flex;
                gap: var(--space-2);
                justify-content: flex-end;
            }

            /* Произношение */
            .pron-card {
                background: var(--glass-solid-strong);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
                padding: var(--space-5);
                margin-bottom: var(--space-4);
            }

            .pron-card-title {
                font-size: var(--text-base);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: 0 0 var(--space-4);
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }

            .pron-card-title .count {
                font-size: var(--text-xs);
                font-weight: var(--font-normal);
                color: var(--text-tertiary);
            }

            .fields-grid {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-3);
                margin-bottom: var(--space-4);
            }

            .fields-grid.two-col { grid-template-columns: repeat(2, minmax(0, 1fr)); }

            @container voice (max-width: 42rem) {
                .grid, .fields-grid, .fields-grid.two-col {
                    grid-template-columns: minmax(0, 1fr);
                }
                .tabs, .row, .actions-row, .rule-item { flex-wrap: wrap; }
                .tab-btn { flex: 1 1 auto; justify-content: center; padding-inline: var(--space-2); }
                .grid, .pron-card { margin-inline: var(--space-2); }
            }

            .toggles-row {
                display: flex;
                gap: var(--space-6);
                margin-bottom: var(--space-4);
                flex-wrap: wrap;
            }
            .switch-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .switch-label {
                font-size: var(--text-sm);
                color: var(--text-primary);
                font-weight: var(--font-medium);
            }
            .tab-count {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                background: var(--accent-subtle);
                color: var(--accent);
                border-radius: var(--radius-full);
                padding: 0 var(--space-2);
                line-height: 1.4;
            }

            .actions-row { display: flex; gap: var(--space-2); }

            /* Список правил */
            .rules-list { display: flex; flex-direction: column; gap: var(--space-2); }

            .rule-item {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                transition: background 0.12s;
            }

            .rule-item:hover { background: var(--glass-solid-strong); }
            .rule-item.rule-disabled { opacity: var(--opacity-disabled); }
            .rule-item.rule-editing { border-color: var(--accent); }

            .kind-badge {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-md);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                flex-shrink: 0;
            }

            .kind-alias  { background: var(--info-bg); color: var(--text-blue); }
            .kind-regex  { background: var(--warning-bg); color: var(--warning); }
            .kind-stress { background: var(--success-bg); color: var(--success); }

            .rule-mono {
                font-family: var(--font-mono);
                font-size: var(--text-sm);
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-sm);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                flex: 1;
                min-width: 0;
            }

            .rule-pattern     { color: var(--text-secondary); background: var(--glass-solid-medium); }
            .rule-replacement { color: var(--text-primary); font-weight: var(--font-medium); }
            .rule-arrow       { color: var(--text-tertiary); flex-shrink: 0; }

            .rule-lang {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                flex-shrink: 0;
                background: var(--glass-solid-medium);
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-sm);
                border: 1px solid var(--glass-border-subtle);
            }

            .rule-actions {
                display: flex;
                gap: var(--space-1);
                flex-shrink: 0;
                margin-left: auto;
            }

            .empty-state {
                text-align: center;
                padding: var(--space-8) var(--space-4);
                color: var(--text-tertiary);
                font-size: var(--text-sm);
            }

            /* Секция тестирования */
            .test-result {
                margin-top: var(--space-4);
                padding: var(--space-4);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-medium);
            }

            .test-result.result-changed { border-color: var(--success); background: var(--success-bg); }

            .result-block { margin-bottom: var(--space-3); }
            .result-block:last-child { margin-bottom: 0; }

            .result-label {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
                color: var(--text-tertiary);
                margin-bottom: var(--space-1);
            }

            .result-code {
                font-family: var(--font-mono);
                font-size: var(--text-sm);
                color: var(--text-primary);
                padding: var(--space-2) var(--space-3);
                background: var(--glass-solid-strong);
                border-radius: var(--radius-md);
                white-space: pre-wrap;
                word-break: break-all;
                border: 1px solid var(--glass-border-subtle);
            }

            .no-change-note {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                margin-top: var(--space-2);
                display: flex;
                align-items: center;
                gap: var(--space-1);
            }

            .test-error {
                margin-top: var(--space-3);
                font-size: var(--text-sm);
                color: var(--error);
            }
        `,
    ];

    static override properties: PropertyDeclarations = {
        // общие
        _activeTab: { state: true },
        // черновики
        _drafts: { state: true },
        _credEditedByKind: { state: true },
        // произношение
        _ruleDraft: { state: true },
        _ruleEditId: { state: true },
        _testText: { state: true },
        _testProvider: { state: true },
        _testResult: { state: true },
    }
    declare _activeTab: string;
    declare _drafts: Record<string, ProviderDraft>;
    declare _credEditedByKind: Record<string, boolean>;
    declare _ruleDraft: RuleDraft;
    declare _ruleEditId: string | null;
    declare _testText: string;
    declare _testProvider: string;
    declare _testResult: PronunciationTestResult | null;
    private _catalog!: OpController;
    private _load!: OpController;
    private _upsert!: OpController;
    private _remove!: OpController;
    private _rulesLoad!: OpController;
    private _rulesCreate!: OpController;
    private _rulesUpdate!: OpController;
    private _rulesDelete!: OpController;
    private _rulesTest!: OpController;
    private _auth!: SelectController<AuthState>;

    constructor() {
        super();
        // ── Voice providers ops ──────────────────────────────────────
        this._catalog = this.useOp('voice/voice_providers_catalog_load');
        this._load    = this.useOp('voice/company_voice_providers_load');
        this._upsert  = this.useOp('voice/company_voice_providers_upsert');
        this._remove  = this.useOp('voice/company_voice_providers_remove');
        // ── Pronunciation ops ─────────────────────────────────────────
        this._rulesLoad   = this.useOp('voice/company_pronunciation_rules_load');
        this._rulesCreate = this.useOp('voice/company_pronunciation_rule_create');
        this._rulesUpdate = this.useOp('voice/company_pronunciation_rule_update');
        this._rulesDelete = this.useOp('voice/company_pronunciation_rule_delete');
        this._rulesTest   = this.useOp('voice/company_pronunciation_rule_test');
        // ── Auth ──────────────────────────────────────────────────────
        this._auth = this.select(s => s.auth);
        // ── Реактивное состояние ──────────────────────────────────────
        this._activeTab        = 'providers';
        this._drafts           = { stt: _emptyProviderDraft(), tts: _emptyProviderDraft() };
        this._credEditedByKind = { stt: false, tts: false };
        this._ruleDraft        = _emptyRuleDraft();
        this._ruleEditId       = null;
        this._testText         = '';
        this._testProvider     = 'litserve';
        this._testResult       = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._reloadAll();
    }

    _activeCompanyId() {
        const auth = this._auth.value;
        if (!auth) return null;
        const cid = auth.activeCompanyId;
        if (typeof cid !== 'string' || cid.length === 0) return null;
        return cid;
    }

    async _reloadAll() {
        const company_id = this._activeCompanyId();
        if (!company_id) return;
        await Promise.all([
            this._catalog.run({}),
            this._load.run({ company_id }),
            this._rulesLoad.run({ company_id }),
        ]);
        const result = this._load.lastResult;
        const items = isPlainRecord(result) && Array.isArray(result.items) ? result.items : null;
        if (items !== null) {
            const drafts: Record<string, ReturnType<typeof _emptyProviderDraft>> = { stt: _emptyProviderDraft(), tts: _emptyProviderDraft() };
            for (const item of items) {
                if (isPlainRecord(item) && typeof item.kind === 'string') drafts[item.kind] = _itemToDraft(item);
            }
            this._drafts = drafts;
        }
        this._credEditedByKind = { stt: false, tts: false };
    }

    async _reloadRules() {
        const company_id = this._activeCompanyId();
        if (!company_id) return;
        await this._rulesLoad.run({ company_id });
    }

    // ── Voice providers helpers ──────────────────────────────────────────────

    _secretsMetaForKind(kind: string): Record<string, unknown> | null {
        const loaded = this._load.lastResult;
        if (!isPlainRecord(loaded) || !Array.isArray(loaded.items)) return null;
        for (const it of loaded.items) {
            if (!isPlainRecord(it) || it.kind !== kind || !isPlainRecord(it.secrets_meta)) {
                continue;
            }
            return it.secrets_meta;
        }
        return null;
    }

    _requireDraft(kind: string): ProviderDraft {
        const draft = this._drafts[kind];
        if (draft === undefined) {
            throw new Error(`company-voice-providers: draft ${kind} required`);
        }
        return draft;
    }

    _setField(kind: string, field: string, value: unknown) {
        if (typeof value !== 'string') {
            throw new Error('company-voice-providers: field value must be a string');
        }
        const nextDraft = { ...this._requireDraft(kind) };
        switch (field) {
            case 'provider':
                nextDraft.provider = value;
                nextDraft.secrets = _emptySecretsDraft();
                this._credEditedByKind = { ...this._credEditedByKind, [kind]: false };
                break;
            case 'model':
                nextDraft.model = value;
                break;
            case 'voice':
                nextDraft.voice = value;
                break;
            case 'language':
                nextDraft.language = value;
                break;
            case 'sample_rate':
                nextDraft.sample_rate = value;
                break;
            case 'threshold':
                nextDraft.threshold = value;
                break;
            case 'response_format':
                nextDraft.response_format = value;
                break;
            default:
                throw new Error(`company-voice-providers: unknown field ${field}`);
        }
        this._drafts = { ...this._drafts, [kind]: nextDraft };
    }

    _setSecret(kind: string, field: string, value: unknown) {
        if (typeof value !== 'string') {
            throw new Error('company-voice-providers: secret value must be a string');
        }
        const draft = this._requireDraft(kind);
        const secrets = { ...draft.secrets };
        switch (field) {
            case 'api_key':
                secrets.api_key = value;
                break;
            case 'folder_id':
                secrets.folder_id = value;
                break;
            case 'client_id':
                secrets.client_id = value;
                break;
            case 'client_secret':
                secrets.client_secret = value;
                break;
            case 'scope':
                secrets.scope = value;
                break;
            default:
                throw new Error(`company-voice-providers: unknown secret ${field}`);
        }
        this._drafts = { ...this._drafts, [kind]: { ...draft, secrets } };
        this._credEditedByKind = { ...this._credEditedByKind, [kind]: true };
    }

    _modelOptions(kind: string, provider: string) {
        const catalog = this._catalog.lastResult;
        if (!isPlainRecord(catalog)) return [];
        const models = (value: unknown): unknown[] => {
            if (!Array.isArray(value)) {
                throw new Error('company voice providers: model list must be an array');
            }
            return value;
        };
        if (provider === 'litserve') return kind === 'stt' ? [...models(catalog.stt_litserve_models)] : [...models(catalog.tts_litserve_models)];
        if (provider === 'cloud_ru')  return kind === 'stt' ? [...models(catalog.cloud_ru_stt_models)] : [...models(catalog.cloud_ru_tts_models)];
        if (provider === 'yandex')    return [...models(catalog.yandex_speech_models)];
        if (provider === 'sber')      return [...models(catalog.sber_speech_models)];
        return [];
    }

    _secretsPayload(kind: string, provider: string) {
        const s = this._requireDraft(kind).secrets;
        if (provider === 'cloud_ru') {
            const ak = _trimOrEmpty(s.api_key);
            return { api_key: ak !== '' ? ak : null };
        }
        if (provider === 'yandex') {
            const ak = _trimOrEmpty(s.api_key);
            const fd = _trimOrEmpty(s.folder_id);
            return { api_key: ak !== '' ? ak : null, folder_id: fd !== '' ? fd : null };
        }
        if (provider === 'sber') {
            const ci = _trimOrEmpty(s.client_id);
            const cs = _trimOrEmpty(s.client_secret);
            const sc = _trimOrEmpty(s.scope);
            return { client_id: ci !== '' ? ci : null, client_secret: cs !== '' ? cs : null, scope: sc !== '' ? sc : null };
        }
        return {};
    }

    async _saveProvider(kind: string) {
        const company_id = this._activeCompanyId();
        if (!company_id) return;
        const draft = this._requireDraft(kind);
        if (draft.provider.length === 0) {
            this.toast('frontend:company_voice_providers_page.err_provider_required', { type: 'error' });
            return;
        }
        let sample_rate = null;
        const srTxt = _trimOrEmpty(draft.sample_rate);
        if (srTxt !== '') {
            const sr = Number(srTxt);
            if (!Number.isFinite(sr)) {
                this.toast('frontend:company_voice_providers_page.err_sample_rate_nan', { type: 'error' });
                return;
            }
            sample_rate = sr;
        }
        let threshold = null;
        const thTxt = _trimOrEmpty(draft.threshold);
        if (thTxt !== '') {
            const th = Number(thTxt);
            if (!Number.isFinite(th)) {
                this.toast('frontend:company_voice_providers_page.err_threshold_nan', { type: 'error' });
                return;
            }
            threshold = th;
        }
        const modelTrim = _trimOrEmpty(draft.model);
        const voiceTrim = _trimOrEmpty(draft.voice);
        const langTrim  = _trimOrEmpty(draft.language);
        const rfTrim    = _trimOrEmpty(draft.response_format);
        const payload: Record<string, unknown> = {
            company_id,
            kind,
            provider:        draft.provider,
            model:           modelTrim !== '' ? modelTrim : null,
            voice:           voiceTrim !== '' ? voiceTrim : null,
            language:        langTrim  !== '' ? langTrim  : null,
            sample_rate,
            threshold,
            response_format: rfTrim    !== '' ? rfTrim    : null,
        };
        if (this._credEditedByKind[kind] && _needsCredentials(draft.provider)) {
            payload.secrets = this._secretsPayload(kind, draft.provider);
        }
        await this._upsert.run(payload);
        await this._reloadAll();
    }

    async _resetProvider(kind: string) {
        const company_id = this._activeCompanyId();
        if (!company_id) return;
        await this._remove.run({ company_id, kind });
        this._drafts = { ...this._drafts, [kind]: _emptyProviderDraft() };
        this._credEditedByKind = { ...this._credEditedByKind, [kind]: false };
        await this._reloadAll();
    }

    // ── Pronunciation helpers ────────────────────────────────────────────────

    _getRules(): Record<string, unknown>[] {
        const result = this._rulesLoad.lastResult;
        if (!isPlainRecord(result) || !Array.isArray(result.items)) return [];
        const rows: Record<string, unknown>[] = [];
        for (const item of result.items) {
            if (!isPlainRecord(item)) {
                throw new Error('company-voice-providers: pronunciation rule must be an object');
            }
            rows.push(item);
        }
        return rows;
    }

    _setRuleDraft(field: string, value: unknown) {
        const next = { ...this._ruleDraft };
        switch (field) {
            case 'kind':
            case 'pattern':
            case 'replacement':
            case 'language':
            case 'note':
                if (typeof value !== 'string') {
                    throw new Error(`company-voice-providers: ${field} must be a string`);
                }
                next[field] = value;
                break;
            case 'case_sensitive':
            case 'word_boundary':
            case 'enabled':
                if (typeof value !== 'boolean') {
                    throw new Error(`company-voice-providers: ${field} must be a boolean`);
                }
                next[field] = value;
                break;
            default:
                throw new Error(`company-voice-providers: unknown rule field ${field}`);
        }
        this._ruleDraft = next;
    }

    _startEditRule(item: Record<string, unknown>) {
        const ruleId = item.pronunciation_rule_id;
        if (typeof ruleId !== 'string' || ruleId.length === 0) {
            throw new Error('company-voice-providers: pronunciation_rule_id required');
        }
        if (typeof item.kind !== 'string' || typeof item.pattern !== 'string' || typeof item.replacement !== 'string') {
            throw new Error('company-voice-providers: rule kind, pattern and replacement required');
        }
        this._ruleEditId = ruleId;
        this._ruleDraft = {
            kind: item.kind,
            pattern: item.pattern,
            replacement: item.replacement,
            language: typeof item.language === 'string' ? item.language : '',
            case_sensitive: item.case_sensitive === true,
            word_boundary: item.word_boundary !== false,
            enabled: item.enabled !== false,
            note: typeof item.note === 'string' ? item.note : '',
        };
    }

    _cancelEditRule() {
        this._ruleEditId = null;
        this._ruleDraft = _emptyRuleDraft();
    }

    async _saveRule() {
        const company_id = this._activeCompanyId();
        if (!company_id) return;
        const pattern = this._ruleDraft.pattern.trim();
        const replacement = this._ruleDraft.replacement.trim();
        if (pattern.length === 0 || replacement.length === 0) return;

        const lang = this._ruleDraft.language.trim();
        const note = this._ruleDraft.note.trim();
        const base = {
            company_id,
            kind:           this._ruleDraft.kind,
            pattern,
            replacement,
            language:       lang.length > 0 ? lang : null,
            case_sensitive: this._ruleDraft.case_sensitive === true,
            word_boundary:  this._ruleDraft.word_boundary !== false,
            enabled:        this._ruleDraft.enabled !== false,
            note:           note.length > 0 ? note : null,
        };
        const result = this._ruleEditId
            ? await this._rulesUpdate.run({ ...base, rule_id: this._ruleEditId })
            : await this._rulesCreate.run(base);
        if (result) {
            this._ruleEditId = null;
            this._ruleDraft = _emptyRuleDraft();
            await this._reloadRules();
        }
    }

    async _deleteRule(ruleId: unknown) {
        if (typeof ruleId !== 'string' || ruleId.length === 0) {
            throw new Error('company-voice-providers: rule_id required');
        }
        const company_id = this._activeCompanyId();
        if (!company_id) return;
        const result = await this._rulesDelete.run({ company_id, rule_id: ruleId });
        if (result) {
            if (this._ruleEditId === ruleId) {
                this._ruleEditId = null;
                this._ruleDraft = _emptyRuleDraft();
            }
            await this._reloadRules();
        }
    }

    async _runTest() {
        const company_id = this._activeCompanyId();
        if (!company_id || !this._testText) return;
        this._testResult = null;
        const result = await this._rulesTest.run({
            company_id,
            text:     this._testText,
            provider: this._testProvider,
        });
        if (result === null) {
            const detail = this._rulesTest.error;
            if (typeof detail !== 'string' || detail.length === 0) {
                throw new Error('company-voice-providers: pronunciation test failed without an error');
            }
            return;
        }
        this._testResult = pronunciationTestResult(result);
    }

    // ── Render ───────────────────────────────────────────────────────────────

    override render(): TemplateResult {
        const company_id = this._activeCompanyId();
        if (!company_id) {
            return html`
                <page-header .title=${this.t('company_voice_providers_page.title')}></page-header>
                <p>${this.t('company_voice_providers_page.empty_no_company')}</p>
            `;
        }
        return html`
            <page-header
                .title=${this.t('company_voice_providers_page.title')}
                .subtitle=${this.t('company_voice_providers_page.subtitle')}
            ></page-header>

            <div class="tabs">
                <button
                    class="tab-btn ${this._activeTab === 'providers' ? 'active' : ''}"
                    @click=${() => { this._activeTab = 'providers'; }}
                >
                    <platform-icon name="microphone" size="14"></platform-icon>
                    ${this.t('company_voice_providers_page.tab_providers')}
                </button>
                <button
                    class="tab-btn ${this._activeTab === 'pronunciation' ? 'active' : ''}"
                    @click=${() => { this._activeTab = 'pronunciation'; }}
                >
                    <platform-icon name="edit" size="14"></platform-icon>
                    ${this.t('company_voice_providers_page.tab_pronunciation')}
                    ${this._getRules().length > 0
                        ? html`<span class="tab-count">${this._getRules().length}</span>`
                        : nothing}
                </button>
            </div>

            ${this._activeTab === 'providers'
                ? this._renderProviders()
                : this._renderPronunciation()}
        `;
    }

    // ── Providers tab ─────────────────────────────────────────────────────────

    _renderProviders() {
        const loading = this._load.busy || this._catalog.busy;
        return loading
            ? html`<platform-spinner></platform-spinner>`
            : html`<div class="grid">${KINDS.map((k) => this._renderProviderCard(k))}</div>`;
    }

    _renderProviderCard(kind: string) {
        const draft = this._requireDraft(kind);
        const secretsMeta = this._secretsMetaForKind(kind);
        const busy        = this._upsert.busy || this._remove.busy;
        const providerValues = [
            { value: '', label: this.t('company_voice_providers_page.option_default') },
            ...STT_TTS_UI.map((p) => ({ value: p, label: p })),
        ];
        const rfValues = RESPONSE_FORMATS.map((f) => ({
            value: f,
            label: f === '' ? this.t('company_voice_providers_page.option_default') : f,
        }));
        const opts = this._modelOptions(kind, draft.provider);
        const modelValues = [
            { value: '', label: this.t('company_voice_providers_page.option_default') },
            ...opts.map((id) => ({ value: id, label: id })),
        ];
        return html`
            <div class="card">
                <h3>${this.t(`company_voice_providers_page.title_${kind}`)}</h3>
                <platform-field
                    type="enum" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_provider')}
                    .value=${draft.provider}
                    .config=${{ values: providerValues }}
                    .hint=${this.t(`company_voice_providers_page.hint_${kind}`)}
                    @change=${(e: CustomEvent) => this._setField(kind, 'provider', e.detail.value)}
                ></platform-field>
                ${_needsModel(draft.provider) && opts.length > 0 ? html`
                    <platform-field
                        type="enum" mode="edit"
                        .label=${this.t('company_voice_providers_page.field_model')}
                        .value=${draft.model}
                        .config=${{ values: modelValues }}
                        .hint=${draft.provider === 'litserve' ? this.t('company_voice_providers_page.model_default_litserve') : ''}
                        @change=${(e: CustomEvent) => this._setField(kind, 'model', e.detail.value)}
                    ></platform-field>
                ` : nothing}
                ${kind === 'tts' ? html`
                    <platform-field type="string" mode="edit"
                        .label=${this.t('company_voice_providers_page.field_voice')}
                        .value=${draft.voice}
                        @change=${(e: CustomEvent) => this._setField(kind, 'voice', e.detail.value)}
                    ></platform-field>
                    <platform-field type="enum" mode="edit"
                        .label=${this.t('company_voice_providers_page.field_response_format')}
                        .value=${draft.response_format}
                        .config=${{ values: rfValues }}
                        @change=${(e: CustomEvent) => this._setField(kind, 'response_format', e.detail.value)}
                    ></platform-field>
                ` : nothing}
                <platform-field type="string" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_language')}
                    .value=${draft.language}
                    placeholder="ru-RU"
                    @change=${(e: CustomEvent) => this._setField(kind, 'language', e.detail.value)}
                ></platform-field>
                <platform-field type="string" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_sample_rate')}
                    .value=${draft.sample_rate}
                    placeholder="16000"
                    @change=${(e: CustomEvent) => this._setField(kind, 'sample_rate', e.detail.value)}
                ></platform-field>
                ${this._renderCredentials(kind, draft, secretsMeta)}
                <div class="row">
                    <glass-button variant="ghost" ?disabled=${busy}
                        @click=${() => this._resetProvider(kind)}
                    >${this.t('company_voice_providers_page.action_reset')}</glass-button>
                    <glass-button variant="primary" ?disabled=${busy}
                        @click=${() => this._saveProvider(kind)}
                    >${this.t('company_voice_providers_page.action_save')}</glass-button>
                </div>
            </div>
        `;
    }

    _renderCredentials(kind: string, draft: ProviderDraft, secretsMeta: Record<string, unknown> | null) {
        if (!_needsCredentials(draft.provider)) return nothing;
        const p = draft.provider;
        const placeholder = (flag: unknown) =>
            flag === true ? this.t('company_voice_providers_page.placeholder_secret_set') : '';
        return html`
            <h4>${this.t('company_voice_providers_page.credentials_heading')}</h4>
            ${p === 'cloud_ru' || p === 'yandex' ? html`
                <platform-field type="string" input-type="password" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_api_key')}
                    .value=${draft.secrets.api_key}
                    .placeholder=${placeholder(secretsMeta === null ? false : secretsMeta.api_key_set)}
                    @change=${(e: CustomEvent) => this._setSecret(kind, 'api_key', e.detail.value)}
                ></platform-field>
            ` : nothing}
            ${p === 'yandex' ? html`
                <platform-field type="string" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_folder_id')}
                    .value=${draft.secrets.folder_id}
                    @change=${(e: CustomEvent) => this._setSecret(kind, 'folder_id', e.detail.value)}
                ></platform-field>
            ` : nothing}
            ${p === 'sber' ? html`
                <platform-field type="string" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_client_id')}
                    .value=${draft.secrets.client_id}
                    @change=${(e: CustomEvent) => this._setSecret(kind, 'client_id', e.detail.value)}
                ></platform-field>
                <platform-field type="string" input-type="password" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_client_secret')}
                    .value=${draft.secrets.client_secret}
                    .placeholder=${placeholder(secretsMeta === null ? false : secretsMeta.client_secret_set)}
                    @change=${(e: CustomEvent) => this._setSecret(kind, 'client_secret', e.detail.value)}
                ></platform-field>
                <platform-field type="string" mode="edit"
                    .label=${this.t('company_voice_providers_page.field_scope')}
                    .value=${draft.secrets.scope}
                    @change=${(e: CustomEvent) => this._setSecret(kind, 'scope', e.detail.value)}
                ></platform-field>
            ` : nothing}
        `;
    }

    // ── Pronunciation tab ─────────────────────────────────────────────────────

    _renderPronunciation() {
        return html`
            ${this._renderRuleForm()}
            ${this._renderRulesList()}
            ${this._renderTestSection()}
        `;
    }

    _renderRuleForm() {
        const d      = this._ruleDraft;
        const isEdit = Boolean(this._ruleEditId);
        const isBusy = this._rulesCreate.busy || this._rulesUpdate.busy;
        const canSave = d.pattern.trim().length > 0 && d.replacement.trim().length > 0 && !isBusy;

        return html`
            <div class="pron-card">
                <h3 class="pron-card-title">
                    <platform-icon name="${isEdit ? 'edit' : 'plus'}" size="16"></platform-icon>
                    ${isEdit
                        ? this.t('pronunciation_rules_page.form_edit')
                        : this.t('pronunciation_rules_page.form_add')}
                </h3>

                <div class="fields-grid">
                    <platform-field type="enum" mode="edit"
                        label="${this.t('pronunciation_rules_page.field_kind')}"
                        .value=${d.kind}
                        .config=${{ values: KIND_OPTIONS }}
                        @change=${(e: CustomEvent) => this._setRuleDraft('kind', e.detail.value)}
                    ></platform-field>
                    <platform-field type="string" mode="edit"
                        label="${this.t('pronunciation_rules_page.field_pattern')}"
                        .value=${d.pattern}
                        placeholder="Хуманитик"
                        @change=${(e: CustomEvent) => this._setRuleDraft('pattern', e.detail.value)}
                    ></platform-field>
                    <platform-field type="string" mode="edit"
                        label="${this.t('pronunciation_rules_page.field_replacement')}"
                        .value=${d.replacement}
                        placeholder="хуманитэк"
                        @change=${(e: CustomEvent) => this._setRuleDraft('replacement', e.detail.value)}
                    ></platform-field>
                </div>

                <div class="fields-grid two-col">
                    <platform-field type="string" mode="edit"
                        label="${this.t('pronunciation_rules_page.field_language')}"
                        .value=${d.language}
                        placeholder="ru"
                        .hint=${this.t('pronunciation_rules_page.hint_language')}
                        @change=${(e: CustomEvent) => this._setRuleDraft('language', e.detail.value)}
                    ></platform-field>
                    <platform-field type="string" mode="edit"
                        label="${this.t('pronunciation_rules_page.field_note')}"
                        .value=${d.note}
                        placeholder="${this.t('pronunciation_rules_page.placeholder_note')}"
                        @change=${(e: CustomEvent) => this._setRuleDraft('note', e.detail.value)}
                    ></platform-field>
                </div>

                <div class="toggles-row">
                    <div class="switch-row">
                        <platform-switch
                            aria-label=${this.t('pronunciation_rules_page.field_word_boundary')}
                            ?checked=${d.word_boundary}
                            @change=${(e: CustomEvent) => this._setRuleDraft('word_boundary', e.detail.value)}
                        ></platform-switch>
                        <span class="switch-label">${this.t('pronunciation_rules_page.field_word_boundary')}</span>
                        <platform-help-hint .text=${this.t('pronunciation_rules_page.hint_word_boundary')}></platform-help-hint>
                    </div>
                    <div class="switch-row">
                        <platform-switch
                            aria-label=${this.t('pronunciation_rules_page.field_case_sensitive')}
                            ?checked=${d.case_sensitive}
                            @change=${(e: CustomEvent) => this._setRuleDraft('case_sensitive', e.detail.value)}
                        ></platform-switch>
                        <span class="switch-label">${this.t('pronunciation_rules_page.field_case_sensitive')}</span>
                    </div>
                    <div class="switch-row">
                        <platform-switch
                            aria-label=${this.t('pronunciation_rules_page.field_enabled')}
                            ?checked=${d.enabled}
                            @change=${(e: CustomEvent) => this._setRuleDraft('enabled', e.detail.value)}
                        ></platform-switch>
                        <span class="switch-label">${this.t('pronunciation_rules_page.field_enabled')}</span>
                    </div>
                </div>

                <div class="actions-row">
                    <glass-button ?disabled=${!canSave} @click=${this._saveRule}>
                        ${isBusy
                            ? html`<platform-spinner size="sm"></platform-spinner>`
                            : html`<platform-icon name="${isEdit ? 'check' : 'plus'}" size="14"></platform-icon>`}
                        ${isEdit
                            ? this.t('pronunciation_rules_page.btn_update')
                            : this.t('pronunciation_rules_page.btn_add')}
                    </glass-button>
                    ${isEdit ? html`
                        <glass-button variant="ghost" @click=${this._cancelEditRule}>
                            ${this.t('pronunciation_rules_page.btn_cancel')}
                        </glass-button>
                    ` : nothing}
                </div>
            </div>
        `;
    }

    _renderRulesList() {
        const rules      = this._getRules();
        const isLoading  = this._rulesLoad.busy;
        const isDeleting = this._rulesDelete.busy;
        return html`
            <div class="pron-card">
                <h3 class="pron-card-title">
                    <platform-icon name="database" size="16"></platform-icon>
                    ${this.t('pronunciation_rules_page.section_rules')}
                    ${rules.length > 0
                        ? html`<span class="count">(${rules.length})</span>`
                        : nothing}
                </h3>
                ${isLoading
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : rules.length === 0
                        ? html`<platform-empty-state icon="microphone" title=${this.t('pronunciation_rules_page.empty')}></platform-empty-state>`
                        : html`
                            <div class="rules-list">
                                ${rules.map((rule) => this._renderRuleItem(rule, isDeleting))}
                            </div>`}
            </div>
        `;
    }

    _renderRuleItem(item: Record<string, unknown>, isDeleting: boolean) {
        const ruleId = item.pronunciation_rule_id;
        if (typeof ruleId !== 'string' || ruleId.length === 0) {
            throw new Error('company-voice-providers: pronunciation_rule_id required');
        }
        const isEditing = this._ruleEditId === ruleId;
        const language = typeof item.language === 'string' ? item.language : '';
        return html`
            <div class="rule-item
                ${item.enabled === false ? 'rule-disabled' : ''}
                ${isEditing ? 'rule-editing' : ''}
            ">
                <span class="kind-badge ${kindClass(item.kind)}">
                    <platform-icon name="${kindIcon(item.kind)}" size="14"></platform-icon>
                    ${item.kind}
                </span>
                <span class="rule-mono rule-pattern">${item.pattern}</span>
                <span class="rule-arrow">→</span>
                <span class="rule-mono rule-replacement">${item.replacement}</span>
                ${language.length > 0 ? html`<span class="rule-lang">${language}</span>` : nothing}
                <span class="rule-actions">
                    <glass-button size="sm" variant="ghost"
                        title="${this.t('pronunciation_rules_page.btn_edit')}"
                        ?disabled=${Boolean(this._ruleEditId)}
                        @click=${() => this._startEditRule(item)}
                    ><platform-icon name="edit" size="14"></platform-icon></glass-button>
                    <glass-button size="sm" variant="ghost"
                        title="${this.t('pronunciation_rules_page.btn_delete')}"
                        ?disabled=${isDeleting}
                        @click=${() => this._deleteRule(ruleId)}
                    ><platform-icon name="trash" size="14"></platform-icon></glass-button>
                </span>
            </div>
        `;
    }

    _renderTestSection() {
        const result = this._testResult;
        const isBusy = this._rulesTest.busy;
        return html`
            <div class="pron-card">
                <h3 class="pron-card-title">
                    <platform-icon name="settings" size="16"></platform-icon>
                    ${this.t('pronunciation_rules_page.test_title')}
                </h3>
                <div class="fields-grid two-col">
                    <platform-field type="text" mode="edit"
                        label="${this.t('pronunciation_rules_page.test_input')}"
                        .value=${this._testText}
                        placeholder="Хуманитик — платформа автоматизации"
                        @change=${(e: CustomEvent) => { this._testText = e.detail.value; this._testResult = null; }}
                    ></platform-field>
                    <platform-field type="enum" mode="edit"
                        label="${this.t('pronunciation_rules_page.test_provider')}"
                        .value=${this._testProvider}
                        .config=${{ values: _providerOptions() }}
                        @change=${(e: CustomEvent) => { this._testProvider = e.detail.value; this._testResult = null; }}
                    ></platform-field>
                </div>
                <glass-button ?disabled=${!this._testText || isBusy} @click=${this._runTest}>
                    ${isBusy
                        ? html`<platform-spinner size="sm"></platform-spinner>`
                        : html`<platform-icon name="check" size="14"></platform-icon>`}
                    ${this.t('pronunciation_rules_page.test_run')}
                </glass-button>
                ${typeof this._rulesTest.error === 'string' && this._rulesTest.error.length > 0 ? html`
                    <p class="test-error" role="alert">${this.t('action_failed', { detail: this._rulesTest.error }, 'common')}</p>
                ` : nothing}
                ${result ? html`
                    <div class="test-result ${result.changed ? 'result-changed' : ''}">
                        <div class="result-block">
                            <div class="result-label">${this.t('pronunciation_rules_page.test_original')}</div>
                            <div class="result-code">${result.original}</div>
                        </div>
                        <div class="result-block">
                            <div class="result-label">${this.t('pronunciation_rules_page.test_transformed')}</div>
                            <div class="result-code">${result.transformed}</div>
                        </div>
                        ${!result.changed ? html`
                            <div class="no-change-note">
                                <platform-icon name="check" size="13"></platform-icon>
                                ${this.t('pronunciation_rules_page.test_no_change')}
                            </div>
                        ` : nothing}
                    </div>
                ` : nothing}
            </div>
        `;
    }
}

customElements.define('frontend-company-voice-providers-page', FrontendCompanyVoiceProvidersPage);
