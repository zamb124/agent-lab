/**
 * Страница API Keys — управление API ключами компании.
 *
 * Источник данных — ресурс 'frontend/api_keys' (createResourceCollection),
 * подключённый через `this.useResource(...)`. Страница не знает про httpRequest,
 * не описывает селекторов, не дёргает CoreEvents и не импортирует объект ресурса.
 * Поле `lastSecret` живёт в том же slice (extraReducer ресурса) и показывается в
 * баннере до явного `dismissSecret()`.
 */
import '@platform/lib/components/platform-price-chip.js';
import { PROVIDER_SETTINGS_PATH, providerSettingsPath } from '@platform/lib/components/llm/model-choice.js';
import { resolveDocumentationHref } from '@platform/lib/utils/documentation-url.js';
import { formatBillingNumber, formatBillingRub } from '@platform/lib/utils/company-prices.js';
import { formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';
import { instantMilliseconds } from '@platform/lib/utils/instant.js';
import { formatPlatformDate, formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-segmented-control.js';
import examples from '../../../../../core/ai/router_quickstart.json' with { type: 'json' };
import '@platform/lib/components/platform-filter-bar.js';
import { iconOnlyShape } from '@platform/lib/styles/shared/button.styles.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
import { html, css, nothing } from 'lit';
import { consumeMemoryEntry } from '@platform/lib/utils/memory-entry.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { RouterProjectLimitsModal } from '../../modals/router-project-limits-modal.js';
import { FrontendCreateApiKeyModal } from '../../modals/create-api-key-modal.js';
import { FrontendEditApiKeyModal } from '../../modals/edit-api-key-modal.js';
import type { CSSResultGroup, PropertyValues, TemplateResult } from 'lit';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { RouterMethodGroups, type ApiKeyListItem, type RouterActivityItem, type Money, type RouterMethod, type RouterProjectMethod } from '@platform/lib/events/wire/frontend.gen.js';

import type { RouterKeyRotationPayload } from '@platform/lib/events/wire/frontend.gen.js';
import { routerOfferSearch, routerOfferTerms } from '../../_helpers/router-key.js';
import { ROUTER_WORKSPACE } from '../../app/frontend-routes.js';

const PROJECT_PAGE_SIZE = 6;
const clients = examples.map(({ label, language }) => ({ label, value: language }));

export class FrontendApiKeysPage extends PlatformPage {
    static override properties = {
        section: { type: String },
        _keyQuery: { state: true },
        _archiveOpen: { state: true },
        _managementKey: { state: true },
        _pendingRotation: { state: true },
        _example: { state: true },
        _activityProject: { state: true },
        _activityKey: { state: true },
        _requestId: { state: true },
        _lookupId: { state: true },
        _activityCursors: { state: true },
        _catalogQuery: { state: true },
        _catalogTask: { state: true },
        _catalogMode: { state: true },
        _catalogContext: { state: true },
        _catalogCount: { state: true },
        _projectQuery: { state: true },
        _projectCount: { state: true },
    };
    declare _activityProject: string | null;
    declare _activityKey: string | null;
    declare _example: string;
    declare _requestId: string;
    declare _lookupId: string;
    declare _activityCursors: string[];
    declare _archiveOpen: boolean;
    private readonly _archive = this.useOp('frontend/router_key_archive');
    declare _managementKey: string | null;
    declare _pendingRotation: RouterKeyRotationPayload | null;
    private readonly _rotate = this.useOp('frontend/router_key_rotation');
    private readonly _history = this.useOp('frontend/router_key_history');
    private readonly _pause = this.useOp('frontend/router_key_pause');
    private readonly _activity = this.useOp('frontend/router_project_activity');
    declare _catalogQuery: string;
    declare _catalogTask: string;
    declare _catalogMode: string;
    declare _catalogContext: string;
    declare _catalogCount: number;
    private readonly _catalog = this.useResource('frontend/router_project_models');
    declare _projectQuery: string;
    declare _projectCount: number;
    declare section: 'ai-router' | 'ai-router-catalog' | 'ai-router-keys' | 'ai-router-projects' | 'api-keys';
    declare _keyQuery: string;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        responsiveTableStyles,
        css`
            :host { display: block; container-type: inline-size; color: var(--text-primary); }

            .workspace { display: flex; flex-wrap: wrap; gap: var(--space-1); margin-bottom: var(--space-4); }
            .workspace a { text-decoration: none; color: var(--text-secondary); padding: var(--space-3);
                font-weight: var(--font-medium); border-radius: var(--radius-md); }
            .workspace a:hover, .workspace [aria-current] { background: var(--glass-solid-medium); color: var(--text-primary); }
            .workspace [aria-current] { box-shadow: inset 0 0 0 1px var(--glass-border-medium); }
            .key-modes {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 20rem), 1fr));
                gap: var(--space-4);
                margin-block: var(--space-4);
            }
            .key-modes article {
                min-width: 0; overflow-wrap: anywhere;
                display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3);
                padding: var(--space-5);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-lg);
            }
            .mode-actions { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-4); }
            .catalog { margin-block: var(--space-4); }
            .catalog header, .catalog article, .catalog-actions, .methods { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
            .catalog header, .catalog article { justify-content: space-between; }
            .catalog-actions { gap: var(--space-3); }
            .catalog h2 { font-size: var(--text-lg); color: var(--text-primary); margin: 0; }
            .catalog a { display: inline-flex; align-items: center; min-height: 48px; }
            .catalog p, .catalog small { color: var(--text-secondary); line-height: 1.5; }
            .catalog p { margin: 0 0 var(--space-3); }
            .catalog article { padding-block: var(--space-3); border-bottom: 1px solid var(--glass-border-subtle); overflow-wrap: anywhere; }
            .catalog .origin { display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: center; margin-bottom: var(--space-1); }
            .origin .payer { font-weight: var(--font-medium); padding: 2px var(--space-2); border-radius: var(--radius-full);
                color: var(--text-primary); background: var(--glass-solid-medium); }
            .origin .payer[data-mode=byok] { background: color-mix(in srgb, var(--accent) 12%, transparent); }
            .catalog article a { font-size: var(--text-sm); min-height: 44px; gap: var(--space-1); overflow-wrap: anywhere; }
            .catalog strong { display: block; font-family: var(--font-mono); color: var(--text-primary); }
            .methods { min-width: 0; align-items: flex-end; }
            .method { display: grid; gap: var(--space-1); min-width: 0; max-width: 18rem; }
            .method small { font-variant-numeric: tabular-nums; }
            .method [data-recipient] { display: flex; align-items: center; gap: var(--space-2); overflow-wrap: anywhere; }
            .image-options { flex-basis: 100%; min-width: 0; font-size: var(--text-sm); }
            .image-options summary { color: var(--accent); cursor: pointer; padding-block: var(--space-3); }
            .image-options dl {
                display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr);
                padding: var(--space-3); margin: 0; border-radius: var(--radius-md);
                gap: var(--space-2); background: var(--glass-solid-medium); line-height: 1.5;
            }
            .image-options dt { color: var(--text-secondary); }
            .image-options dd { margin: 0; font-variant-numeric: tabular-nums; }
            .catalog .task { display: block; margin-top: var(--space-1); color: var(--text-secondary); font-size: var(--text-sm); }
            .catalog .empty-action {
                display: flex; align-items: center; flex-wrap: wrap; gap: 0 var(--space-3);
                margin-top: var(--space-3); padding: var(--space-3) var(--space-4) var(--space-1);
                border: 1px solid var(--glass-border-subtle); border-radius: var(--radius-md);
            }
            .catalog .empty-action p { margin: 0; width: 100%; }
            .projects { margin-block: var(--space-5); }
            .projects header, .activity header { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; }
            .projects article {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.5fr) auto;
                align-items: center; gap: var(--space-3);
                padding-block: var(--space-4); border-bottom: 1px solid var(--glass-border-medium);
                overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
            }
            .project-actions { display: flex; flex-direction: column; gap: var(--space-1); }
            .activity { padding: var(--space-3); background: var(--glass-solid-subtle); border-radius: var(--radius-md); }
            .lookup { display: flex; gap: var(--space-2); flex-wrap: wrap; align-items: end; margin-block: var(--space-2); }
            .lookup platform-field { flex: 1 1 11rem; min-width: 0; }
            .activity ul { padding: 0; list-style: none; margin: 0; }
            .activity li {
                display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
                gap: var(--space-3) var(--space-5); align-items: start; padding: var(--space-4);
                background: var(--bg-primary); border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md); overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
            }
            .activity li + li { margin-top: var(--space-2); }
            .receipt-head { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: var(--space-2);
                justify-content: space-between; align-items: baseline; }
            .receipt-head strong { font-size: var(--text-base); }
            .receipt-state { display: inline-flex; align-items: center; gap: var(--space-1);
                font-weight: var(--font-medium); color: var(--text-secondary); }
            .receipt-state::before { content: ''; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
            .receipt-state[data-state=settled] { color: var(--success); }
            .receipt-state[data-state=reconciliation] { color: var(--warning); }
            .receipt-state[data-state=rejected] { color: var(--error); }
            .receipt-usage { font-variant-numeric: tabular-nums; padding: var(--space-2) var(--space-3); border-radius: var(--radius-md);
                background: var(--glass-solid-subtle); }
            .activity .receipt-usage small:not(.cache-writes) { display: flex; justify-content: space-between; gap: var(--space-2); }
            .receipt-usage b { flex-shrink: 0; max-width: 52%; text-align: end; color: var(--text-primary); font-weight: var(--font-medium); }
            .price summary {
                cursor: pointer; color: var(--text-primary); padding-block: var(--space-3);
                font-size: var(--text-sm); font-weight: 600;
            }
            .price dl { margin: 0; display: grid; gap: var(--space-2); font-size: var(--text-sm); }
            .price dl > div { display: flex; flex-wrap: wrap; justify-content: space-between; gap: var(--space-1) var(--space-2); }
            .price dt { color: var(--text-secondary); }
            .price dd { margin: 0; color: var(--text-primary); text-align: end; margin-inline-start: auto; }
            .price dl > div:last-child { padding-block: var(--space-2); border-top: 1px solid var(--glass-border-medium); }
            .price dl > div:last-child :is(dt, dd) { font-weight: 600; color: var(--text-primary); }
            .receipt-id { display: flex; align-items: center; gap: var(--space-1); justify-content: space-between; }
            .receipt-id small { min-width: 0; font-size: var(--text-xs); overflow-wrap: anywhere; }
            .receipt-usage progress { display: block; width: 100%; height: var(--space-2);
                margin-block: var(--space-1) var(--space-2); accent-color: var(--accent); }
            .cache-writes span { display: inline-block; max-width: 100%; }
            .cache-comparison { margin-top: var(--space-2); padding-inline-start: var(--space-2); border-inline-start: 2px solid var(--glass-border-subtle); }
            .cache-comparison[data-effect=saving] { border-color: var(--accent); }
            .activity h3 { margin: 0; font-size: var(--text-base); }
            .activity p { font-size: var(--text-sm); line-height: var(--leading-normal); margin: var(--space-2) 0; color: var(--text-secondary); }
            @container (max-width: 46rem) {
                .activity li { grid-template-columns: minmax(0, 1fr); }
                .projects article { grid-template-columns: 1fr; justify-items: start; }
                .project-actions { flex-direction: row; flex-wrap: wrap; }
            }
            .projects strong { color: var(--text-primary); }
            .projects small { display: block; color: var(--text-secondary); line-height: 1.6; }
            @container (max-width: 28rem) {
                .catalog-actions { width: 100%; justify-content: space-between; }
                .methods { flex-basis: 100%; }
                .method { flex: 1 1 12rem; }
            }
            .projects h2, .key-modes h2 { color: var(--text-primary); margin: 0; font-size: var(--text-lg); }
            .key-modes p { margin: 0; flex: 1; color: var(--text-secondary); line-height: 1.5; }
            .key-modes a { display: inline-flex; align-items: center; min-height: 48px; color: var(--text-primary); }
            .info-banner {
                display: flex; gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-left: 3px solid var(--info);
                border-radius: var(--radius-md);
                margin-bottom: var(--space-4);
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .info-banner strong { color: var(--text-primary); margin-right: var(--space-1); }

            .secret-banner {
                display: grid; grid-template-columns: minmax(0, 1fr);
                padding: var(--space-4) var(--space-5) var(--space-5);
                background: var(--bg-primary);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-lg);
                margin-bottom: var(--space-5);
            }
            .secret-banner:has(.quickstart) { padding-bottom: 0; }
            .secret-banner .head {
                display: flex; gap: var(--space-2); align-items: center;
                color: var(--text-primary); font-size: var(--text-base); font-weight: var(--font-semibold);
            }
            .secret-banner .head button { margin-inline-start: auto; margin-inline-end: calc(-1 * var(--space-2)); }
            .secret-banner .success-mark {
                display: inline-grid; place-items: center; width: 24px; height: 24px; flex: none;
                color: var(--success); background: color-mix(in srgb, var(--success) 12%, transparent);
                border-radius: 50%;
            }
            .secret-banner .warning {
                margin: var(--space-1) 0 var(--space-4);
                color: var(--text-secondary); font: inherit; font-size: var(--text-sm); line-height: 1.5;
            }
            .secret-banner .secret {
                display: grid; grid-template-columns: minmax(0, 1fr) auto;
                align-items: stretch; gap: var(--space-3);
            }
            .secret code {
                display: flex; align-items: center; min-width: 0;
                padding: var(--space-2) var(--space-3);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                font-size: var(--text-sm); color: var(--text-primary);
                overflow-wrap: anywhere; user-select: all;
            }
            .secret .btn { height: auto; }
            .secret .btn platform-icon { flex: none; }
            @container (max-width: 28rem) {
                .secret-banner { padding-inline: var(--space-4); padding-top: var(--space-3); }
                .secret-banner .secret { gap: var(--space-2); }
                .secret .btn { ${iconOnlyShape} }
                .secret .btn span { display: none; }
            }
            .secret-banner .actions, .quickstart .tools { display: flex; flex-wrap: wrap; gap: var(--space-2); }
            .quickstart { margin-block-start: var(--space-5); overflow-wrap: anywhere; }
            .quickstart p { color: var(--text-secondary); font-size: var(--text-sm); line-height: 1.55; margin: var(--space-1) 0 var(--space-3); }
            .quickstart .tools { align-items: center; justify-content: space-between; }
            .quickstart pre { margin: var(--space-2) 0 0; padding: var(--space-3); background: var(--glass-solid-medium);
                font: var(--text-xs)/1.6 var(--font-mono); border-radius: var(--radius-md); white-space: pre-wrap; }

            [data-field=key-search] { display: block; margin-bottom: var(--space-3); }
            .records-table td { font-size: var(--text-sm); }
            code { font-family: var(--font-mono); color: var(--text-secondary); }

            platform-empty-state { margin-top: var(--space-4); }

            .router-access .paused {
                display: inline-flex; align-items: center; gap: var(--space-1);
                color: var(--warning);
            }
            .router-access .paused::before {
                content: ''; inline-size: 0.55em; block-size: 0.8em; box-sizing: border-box;
                border-inline: 0.18em solid currentColor;
            }
            .record-actions:has([data-action=key-activity]) {
                display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: stretch;
            }
            .record-actions .btn { min-height: var(--control-height); padding-inline: var(--space-2); white-space: normal; }
            @container (min-width: 768px) {
                .records-table th:last-child { width: 17rem; }
            }
            @container (max-width: 18rem) {
                .record-actions:has([data-action=key-activity]) { grid-template-columns: 1fr; }
            }
            .key-manage { display: block; margin-block-start: var(--space-1); }
            .key-panel {
                display: grid; gap: var(--space-4); padding: var(--space-4);
                background: var(--glass-solid-subtle); border-radius: var(--radius-md);
                color: var(--text-primary); text-align: start; white-space: normal;
                font-size: var(--text-sm); overflow-wrap: anywhere;
            }
            .archive { display: grid; gap: var(--space-3); min-width: 0; }
            .archive .key-panel { align-items: start; }
            .archive .choices { justify-content: end; }
            @container (max-width: 48rem) {
                .archive .choices { justify-content: start; }
            }
            .key-panel p { color: var(--text-secondary); line-height: var(--leading-relaxed); margin: 0; }
            .key-panel .choices { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
            .key-panel .history-head { display: flex; align-items: center; justify-content: space-between; }
            .key-panel .key-column { display: grid; align-content: start; gap: var(--space-3); min-width: 0; }
            .key-panel .key-column + .key-column { border-block-start: 1px solid var(--glass-border-medium); padding-block-start: var(--space-2); }
            @container (min-width: 48rem) {
                .key-panel { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); padding: var(--space-5); gap: var(--space-6); }
                .key-panel .key-column + .key-column {
                    border-block-start: 0; border-inline-start: 1px solid var(--glass-border-medium);
                    padding-block-start: 0; padding-inline-start: var(--space-6);
                }
            }
            .key-panel .handover { display: grid; gap: var(--space-2); }
            .key-panel .audit {
                display: grid; gap: var(--space-4); padding-inline-start: var(--space-4);
                margin-inline-start: var(--space-1); border-inline-start: 1px solid var(--glass-border-medium);
            }
            .key-panel .event::before {
                content: ''; position: absolute; inset-inline-start: calc(-1 * var(--space-4) - 5px);
                inset-block-start: var(--space-1); width: 9px; height: 9px; border-radius: var(--radius-full);
                background: var(--text-secondary);
            }
            .key-panel .event:first-child::before { background: var(--accent); }
            .key-panel .event { position: relative; display: grid; align-content: start; gap: var(--space-1); }
            .key-panel small { color: var(--text-secondary); font-variant-numeric: tabular-nums; }
            .router-access { display: grid; gap: var(--space-1); overflow-wrap: anywhere; }
            .router-access summary { cursor: pointer; color: var(--text-primary); padding-block: var(--space-2); }
            .router-access small, .records-table td > small { display: block; color: var(--text-secondary); }
            .scopes-cell { display: flex; flex-wrap: wrap; gap: var(--space-1); }
            .scope-tag {
                padding: 2px 8px;
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-full);
                font-size: var(--text-xs); color: var(--text-secondary);
            }
        `,
    ];

    private readonly _company = this.select(state => state.auth.user?.company_id);

    private readonly _canAdmin = this.select(state => state.auth.user?.canAdmin === true);
    private _loadedCompany: string | null = null;

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        const company = this.section === 'api-keys' || this._canAdmin.value ? this._company.value ?? null : null;
        if (company === this._loadedCompany && !changed.has('section')) return;
        this._loadedCompany = company;
        this._archiveOpen = false;
        this._managementKey = null;
        this._pendingRotation = null;
        this._activityProject = null;
        this._activityKey = null;
        this._example = examples[0]!.language;
        this._requestId = '';
        this._lookupId = '';
        this._activityCursors = [];
        this._keyQuery = '';
        if (!company) return;
        if (this.section === 'ai-router-catalog') {
            this._catalogQuery = '';
            this._catalogTask = '';
            this._catalogMode = '';
            this._catalogContext = '';
            this._catalogCount = PROJECT_PAGE_SIZE;
            this._catalog.load();
        } else if (this.section === 'ai-router-projects' || this.section === 'ai-router') {
            this._projectQuery = '';
            this._projectCount = PROJECT_PAGE_SIZE;
            this._projects.load();
        } else {
            this._keys.load();
        }
    }

    private _visibleKey: string | null = null;

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const banner = this.renderRoot.querySelector<HTMLElement>('.secret-banner');
        const key = banner ? this._keys.state.lastSecret?.key_id ?? null : null;
        if (banner && key && key !== this._visibleKey) {
            banner.scrollIntoView({ block: 'nearest' });
            banner.querySelector<HTMLButtonElement>('.btn-primary')?.focus({ preventScroll: true });
        }
        this._visibleKey = key;
        if (this.section === 'api-keys' && this._canAdmin.value && this._company.value && consumeMemoryEntry()) this.openModal(FrontendCreateApiKeyModal, { preset: 'memory' });
    }

    constructor() {
        super();
        this._projectQuery = '';
        this._projectCount = PROJECT_PAGE_SIZE;
        this.section = 'api-keys';
        this._keys = this.useResource('frontend/api_keys');
    }
    private readonly _projects = this.useResource('frontend/router_project_limits');
    private _keys: ControllerFor<'frontend/api_keys'>;


    _create() {
        this.openModal(FrontendCreateApiKeyModal);
    }

    _rename(key: ApiKeyListItem) {
        this.openModal(FrontendEditApiKeyModal, { item: key });
    }

    async _revoke(key: ApiKeyListItem) {
        const keyName = typeof key.name === 'string' ? key.name : '';
        const ok = await platformConfirm(
            this.t('api_keys_page.confirm_revoke', { name: keyName }),
            {
                title: this.t('api_keys_page.revoke_title'),
                variant: 'danger',
                confirmText: this.t('api_keys_page.revoke'),
                cancelText: this.t('api_key_modal.cancel'),
                confirmVariant: 'danger',
            },
        );
        if (!ok) return;
        await this._keys.removeAndWait(key.key_id);
    }

    _copySecret(secret: string) {
        this.copyToClipboard(secret, {
            success_i18n_key: 'api_key_modal.toast_key_copied',
            error_i18n_key: 'api_key_modal.err_copy_failed',
        });
    }

    _dismissSecret() {
        this._keys.dismissSecret(null);
    }

    _renderInfoBanner() {
        return html`
            <div class="info-banner">
                <span><strong>${this.t('api_keys_page.info_lead')}</strong>${this.t('api_keys_page.info_body')}</span>
            </div>
        `;
    }

    private _quickstart() {
        const example = examples.find(item => item.language === this._example);
        if (!example) throw new Error('Invalid Router example');
        const code = example.code.join('\n');
        return html`<details class="quickstart disclosure-row">
            <summary>${this.t('router_console.verify_models')}</summary>
            <p>${this.t('router_console.verify_hint')}</p>
            <div class="tools">
                <platform-segmented-control density="compact" .items=${clients} .value=${this._example}
                    aria-label=${this.t('router_console.client')}
                    @change=${(event: CustomEvent<{ value: string }>) => { this._example = event.detail.value; }}>
                </platform-segmented-control>
                <platform-button density="compact" variant="ghost" icon-only icon="copy" aria-label=${this.t('router_console.copy_example')} title=${this.t('router_console.copy_example')}
                    @click=${() => this.copyToClipboard(code, {
                        success_i18n_key: 'embed_code_modal.toast_copied', error_i18n_key: 'embed_code_modal.err_copy_failed',
                    })}></platform-button>
            </div>
            <pre dir="ltr">${code}</pre>
        </details>`;
    }

    private _renderSecretBanner(key: ApiKeyListItem, secret: string | null) {
        return html`
            <div class="secret-banner" ?data-recovered=${secret === null}>
                <div class="head">
                    ${secret === null ? nothing : html`<span class="success-mark" aria-hidden="true">
                        <platform-icon name="check" size="16"></platform-icon>
                    </span>`}
                    <span>${this.t(secret === null ? 'api_key_modal.already_issued'
                        : this._keys.state.lastSecret?.rotated ? 'api_keys_page.rotated' : 'api_key_modal.success_title')}</span>
                    <button class="btn btn-ghost icon-only" aria-label=${this.t('api_keys_page.hide')}
                        @click=${this._dismissSecret}><platform-icon name="close" size="16"></platform-icon></button>
                </div>
                ${secret === null ? html`
                    <strong>${key.name} · ${key.key_prefix}</strong>
                    <div class="warning" role="status">${this.t('api_key_modal.recover')}</div>
                    <div class="actions">
                        <button class="btn btn-ghost" @click=${() => this._revoke(key)}>${this.t('api_keys_page.revoke')}</button>
                        <button class="btn btn-primary" @click=${this._dismissSecret}>${this.t('api_keys_page.hide')}</button>
                    </div>
                ` : html`
                    <p class="warning">${this.t('api_keys_page.save_now')}</p>
                    <div class="secret">
                        <code dir="ltr">${secret}</code>
                        <button class="btn btn-primary" @click=${() => this._copySecret(secret)}
                            aria-label=${this.t('api_keys_page.copy_title')} title=${this.t('api_keys_page.copy_title')}>
                            <platform-icon name="copy" size="16"></platform-icon>
                            <span>${this.t('api_keys_page.copy_title')}</span>
                        </button>
                    </div>
                    ${key.router_policy ? this._quickstart() : nothing}
                `}
            </div>
        `;
    }

    _renderEmpty() {
        return html`
            <platform-empty-state
                icon="key"
                title=${this.t('api_keys_page.empty_title')}
                hint=${this.t(this.section === 'ai-router-keys' ? 'router_console.empty' : 'api_keys_page.empty_description')}
            ></platform-empty-state>
        `;
    }

    private _amount(value: Money) {
        return formatBillingRub(value, this.platformLocale);
    }

    private _cacheLifetimes() {
        return {
            '5m': this.t('router_console.cache_5m'),
            '30m': this.t('router_console.cache_30m'),
            '1h': this.t('router_console.cache_1h'),
            '12h': this.t('router_console.cache_12h'),
        };
    }

    private _inferenceLabel(endpoint: string) {
        switch (endpoint) {
            case 'audio/speech': return this.t('router_console.speech_characters');
            case 'audio/transcriptions': return this.t('router_console.audio_seconds');
            case 'embeddings':
            case 'rerank': return this.t('router_console.input_tokens');
            default: return this.t('router_console.price_units');
        }
    }

    private _usage(row: RouterActivityItem) {
        if (row.inference_units !== null) {
            return html`<div class="receipt-usage">
                <small data-unit="inference">${this._inferenceLabel(row.endpoint)}
                    <b>${formatPlatformNumber(row.inference_units, this.platformLocale)}</b>
                </small>
            </div>`;
        }
        if (row.prompt_tokens === null && row.completion_tokens === null && row.search_units === null
            && row.reasoning_tokens === null && row.cached_tokens === null && row.cache_write_tokens === null
            && row.uncached_tokens === null && !row.cache_writes.length) return nothing;
        return html`<div class="receipt-usage">${this._cacheUsage(row)}</div>`;
    }

    private _cacheUsage(row: RouterActivityItem) {
        const lifetimes = this._cacheLifetimes();
        const { prompt_tokens: input, cached_tokens: read, cache_write_tokens: write, uncached_tokens: ordinary } = row;
        const complete = input !== null && input > 0 && read !== null && write !== null && ordinary !== null
            && read + write + ordinary === input;
        const share = this.t('router_console.cached_share');
        return html`
            ${complete ? html`
                <small data-unit="cache-share">${share}<b>${formatPlatformNumber(read / input, this.platformLocale,
                    { style: 'percent', maximumFractionDigits: 1 })}</b></small>
                <progress max=${input} value=${read} aria-label=${share}></progress>
            ` : nothing}
            <small>${this.t('router_console.tokens')} <b>${row.prompt_tokens ?? '—'} / ${row.completion_tokens ?? '—'}</b></small>
            ${row.reasoning_tokens !== null ? html`<small data-unit="reasoning">${this.t('router_console.reasoning_in_output')} <b>${row.reasoning_tokens}</b></small>` : nothing}
            ${row.search_units !== null ? html`<small data-unit="search">${this.t('router_console.search_units')} <b>${row.search_units}</b></small>` : nothing}
            ${row.uncached_tokens === null ? '' : html`<small>${this.t('router_console.uncached')} <b>${row.uncached_tokens}</b></small>`}
            <small data-unit="cache-read">${this.t('router_console.price_read')} <b>${read ?? '—'}</b></small>
            <small data-unit="cache-write">${this.t('router_console.price_write')} <b>${write ?? '—'}</b></small>
            ${row.cache_writes.length ? html`<small class="cache-writes">${this.t('router_console.cache_writes')} · ${row.cache_writes
                .map((part, index) => html`${index ? ' · ' : ''}<span>${lifetimes[part.lifetime]} — ${part.tokens}</span>`)}</small>` : ''}
        `;
    }

    private _cacheComparison(row: RouterActivityItem) {
        const comparison = row.pricing?.source === 'tokens' ? row.pricing.comparison : null;
        if (!comparison) return '';
        const label = {
            saving: this.t('router_console.cache_saving'),
            premium: this.t('router_console.cache_premium'),
            unchanged: this.t('router_console.cache_unchanged'),
        }[comparison.effect];
        return html`<div class="cache-comparison" data-effect=${comparison.effect}>
            <strong>${label}${comparison.effect === 'unchanged' ? '' : ' · ' + this._amount(comparison.difference_rub)}</strong>
            <small>${this.t('router_console.cache_baseline')} · ${this._amount(comparison.without_cache_rub)}</small>
        </div>`;
    }

    private _calculation({ pricing, charged_rub, billing_mode, state, endpoint }: RouterActivityItem) {
        if (billing_mode === 'byok') return html`<small>${this.t('router_console.paid_direct')}</small>`;
        if (!pricing || charged_rub === null || state !== 'settled') return nothing;
        const decimal = (value: Money) => formatBillingNumber(value, this.platformLocale);
        const labels = {
            input: this.t('router_console.price_input'), output: this.t('router_console.price_output'),
            read: this.t('router_console.price_read'), write: this.t('router_console.price_write'),
        };
        const lifetimes = this._cacheLifetimes();
        return html`<details class="price" data-source=${pricing.source}>
            <summary>${this.t('router_console.calculation')}</summary>
            <dl>
                ${pricing.source === 'usd' ? html`
                    <div><dt>${this.t('router_console.price_usd')}</dt><dd>${decimal(pricing.cost_usd)} USD</dd></div>
                    <div><dt>${this.t('router_console.fx_rate')} · ${formatPlatformDate(pricing.rate_date, this.platformLocale)}</dt>
                        <dd>${this._amount(pricing.rub_per_usd)}</dd></div>
                    <div><dt>${this.t('router_console.factor')}</dt><dd>× ${decimal(pricing.multiplier)}</dd></div>
                ` : pricing.source === 'inference' ? html`
                    <div><dt>${this._inferenceLabel(endpoint)}</dt><dd>${decimal(pricing.units)}</dd></div>
                    <div><dt>${this.t('router_console.price_unit_rate')}</dt><dd>${this._amount(pricing.unit_rub)}</dd></div>
                ` : pricing.lines.map(line => {
                    const category = line.category;
                    const title = category === 'input' || category === 'output' || category === 'read' || category === 'write'
                        ? labels[category] : labels.write + ' · ' + lifetimes[category];
                    return html`<div><dt>${title}<small>${decimal(line.tokens)} × ${this._amount(line.rate_rub)}</small></dt>
                        <dd>${this._amount(line.subtotal_rub)}</dd></div>`;
                })}
                <div><dt>${this.t('router_console.price_total')}</dt><dd>${this._amount(charged_rub)}</dd></div>
            </dl>
        </details>`;
    }

    private _budget({ router_policy: policy, router_budget: budget }: ApiKeyListItem) {
        if (policy?.billing_mode !== 'managed') return '';
        return html`
            <small>${policy.daily_limit_rub == null ? this.t('api_key_modal.limit_placeholder')
                : this.t('api_keys_page.daily') + ' · ' + this._amount(policy.daily_limit_rub)}</small>
            ${budget ? html`
                ${budget.remaining_rub == null ? '' : html`<strong>
                    ${this.t('api_keys_page.remaining')} · ${this._amount(budget.remaining_rub)}
                </strong>`}
                <small>${this.t('api_keys_page.charged')} · ${this._amount(budget.charged_rub)}</small>
                <small>${this.t('api_keys_page.held')} · ${this._amount(budget.held_rub)}</small>
                <small>${this.t('api_keys_page.reset')} · ${formatPlatformDateTime(budget.resets_at, this.platformLocale)}</small>
            ` : ''}
        `;
    }

    private _readHistory(key: string, before?: number) {
        void this._history.run({ key_id: key, ...(before ? { before } : {}) });
    }

    private _toggleManagement(keyId: string) {
        this._pendingRotation = null;
        this._managementKey = this._managementKey === keyId ? null : keyId;
        if (this._managementKey) this._readHistory(keyId);
    }

    private _keyHistory(key_id: string) {
        const { lastResult, error, busy } = this._history;
        const history = lastResult?.key_id === key_id ? lastResult : null;
        return html`
            <div class="history-head">
                <strong>${this.t('api_keys_page.history')}</strong>
                <platform-button variant="ghost" .disabled=${busy} @click=${() => {
                    if (!this._archiveOpen) this._keys.load();
                    this._readHistory(key_id);
                }}>
                    ${this.t('router_limits.refresh')}</platform-button>
            </div>
            ${error ? html`<p role="alert">${this.t('api_keys_page.history_failed')}</p>`
                : busy || !history ? html`<platform-empty-state loading></platform-empty-state>`
                : html`<div class="audit">
                    ${history.items.length ? history.items.map(item => html`<div class="event">
                        <strong>${this.t('api_keys_page.event_' + item.action)} · v${item.revision}</strong>
                        <small>${formatPlatformDateTime(item.created_at, this.platformLocale)}</small>
                        <small>${this.t('api_keys_page.actor')} · ${item.actor_id}</small>
                        ${item.overlap_until ? html`<small>${this.t('api_keys_page.active_until')} · ${formatPlatformDateTime(item.overlap_until, this.platformLocale)}</small>` : nothing}
                    </div>`) : html`<p>${this.t('api_keys_page.history_empty')}</p>`}
                </div>
                ${history.next_before ? html`<platform-button variant="secondary"
                    @click=${() => this._readHistory(key_id, history.next_before ?? undefined)}
                >${this.t('router_console.older')}</platform-button>` : nothing}`}
        `;
    }

    private _openArchive(offset: number | null) {
        this._activityKey = null;
        this._managementKey = null;
        this._pendingRotation = null;
        this._archiveOpen = offset !== null;
        if (offset !== null) void this._archive.run({ limit: 20, offset });
    }

    private _archiveList() {
        const { lastResult: page, busy, error } = this._archive;
        if (error) return html`<div role="alert">${this.t('api_keys_page.load_failed')}
            <platform-button variant="ghost" @click=${() => this._openArchive(0)}>${this.t('api_key_modal.retry')}</platform-button>
        </div>`;
        if (busy || !page) return html`<platform-empty-state loading></platform-empty-state>`;
        return html`
            ${!page.items.length ? html`<p role="status">${this.t('api_keys_page.archive_empty')}</p>` : nothing}
            ${page.items.map(key => html`
                <section class="key-panel" aria-label=${key.name}>
                    <div class="key-column">
                        <strong>${key.name} · ${key.project_id}</strong>
                        <small>${key.key_id}</small>
                        <small>${this.t('api_keys_page.col_created')} · ${formatPlatformDateTime(key.created_at, this.platformLocale)}</small>
                    </div>
                    <div class="key-column">
                        <div class="choices">
                            <platform-button variant="secondary" data-action="archive-history"
                                aria-expanded=${String(this._managementKey === key.key_id)}
                                @click=${() => this._toggleManagement(key.key_id)}>${this.t('api_keys_page.history')}</platform-button>
                            ${this._activityButton(key.key_id, key.project_id)}
                        </div>
                        ${this._managementKey === key.key_id ? this._keyHistory(key.key_id) : nothing}
                    </div>
                </section>
                ${this._activityKey === key.key_id ? this._projectActivity(key.project_id) : nothing}
            `)}
            ${page.offset > 0 || page.total > page.limit ? html`<div class="record-actions">
                <platform-button variant="secondary" .disabled=${!page.offset}
                    @click=${() => this._openArchive(Math.max(0, page.offset - page.limit))}>${this.t('router_console.newer')}</platform-button>
                <platform-button variant="secondary" .disabled=${page.offset + page.limit >= page.total}
                    @click=${() => this._openArchive(page.offset + page.limit)}>${this.t('router_console.older')}</platform-button>
            </div>` : nothing}`;
    }

    private _keyPanel(key: ApiKeyListItem) {
        if (!key.router_policy) return nothing;
        const { key_id, revision, previous_valid_until: cutoff } = key;
        const now = Date.now();
        const overlap = cutoff && instantMilliseconds(cutoff) > now;
        const canRotate = !key.paused && instantMilliseconds(key.router_policy.expires_at) > now;
        const pending = this._pendingRotation;
        const date = (value?: string | null) => value
            ? formatPlatformDateTime(value, this.platformLocale) : this.t('api_keys_page.unused');
        const choose = (mode: RouterKeyRotationPayload['mode']) => html`
            <platform-button variant="secondary" data-rotation=${mode}
                .disabled=${this._rotate.busy}
                @click=${() => { this._pendingRotation = { key_id, revision, mode }; }}
            >${this.t('api_keys_page.rotation_' + mode)}</platform-button>`;
        return html`<section class="key-panel" aria-label=${key.name}>
            <div class="key-column">
                <div class="handover">
                    <strong>${this.t('api_keys_page.rotate')} · ${key.name}</strong>
                    ${canRotate ? html`<p>${this.t('api_keys_page.rotation_hint')}</p>` : nothing}
                    <small>${this.t('api_keys_page.current_use')} · ${date(key.last_used)}</small>
                    ${cutoff ? html`<small>${this.t('api_keys_page.previous_use')} · ${date(key.previous_last_used)}</small>
                        <strong>${this.t(overlap ? 'api_keys_page.active_until' : 'api_keys_page.ended')} · ${date(cutoff)}</strong>` : nothing}
                </div>
                ${pending?.key_id === key_id && pending.revision === revision ? html`
                    <div class="handover">
                        <strong>${this.t('api_keys_page.rotation_' + pending.mode)}</strong>
                        <p role="status">${this.t('api_keys_page.confirm_' + pending.mode)}</p>
                        <div class="choices">
                            <platform-button variant="ghost" .disabled=${this._rotate.busy}
                                @click=${() => { this._pendingRotation = null; }}>${this.t('api_key_modal.cancel')}</platform-button>
                            <platform-button data-action="confirm-rotation" .disabled=${this._rotate.busy}
                                @click=${async () => {
                                    if (this._rotate.busy) return;
                                    await this._rotate.run(pending);
                                    if (this._pendingRotation !== pending) return;
                                    this._pendingRotation = null;
                                    this._readHistory(key_id);
                                }}>${this.t(pending.mode === 'finish' ? 'api_keys_page.rotation_finish' : 'api_keys_page.rotate')}</platform-button>
                        </div>
                    </div>` : html`<div class="choices">
                        ${overlap ? choose('finish') : canRotate ? html`${choose('hour')}${choose('day')}` : nothing}
                        ${canRotate ? choose('immediate') : nothing}
                        ${canRotate ? html`<platform-button variant="ghost" data-action="copy-rules"
                            @click=${() => this.openModal(FrontendCreateApiKeyModal, { copyFrom: key.router_policy })}
                        >${this.t('api_key_modal.copy_rules')}</platform-button>` : nothing}
                    </div>`}
            </div>
            <div class="key-column">
                ${this._keyHistory(key_id)}
            </div>
        </section>`;
    }

    private _activityButton(keyId: string, projectId: string) {
        return html`<button class="btn btn-ghost" data-action="key-activity"
            aria-expanded=${String(this._activityKey === keyId)}
            ?disabled=${this._activity.busy}
            @click=${() => {
                this._activityKey = this._activityKey === keyId ? null : keyId;
                if (this._activityKey) this._loadActivity(projectId);
            }}>${this.t(this._activityKey === keyId ? 'router_console.hide' : 'router_console.activity')}</button>`;
    }

    _renderRow(k: ApiKeyListItem) {
        const policy = k.router_policy;
        const expired = policy && instantMilliseconds(policy.expires_at) <= Date.now();
        return html`
            <tr>
                <td data-label=${this.t('api_keys_page.col_name')}>${k.name}
                    ${policy && this._canAdmin.value ? html`<platform-button class="key-manage" variant="ghost"
                        data-action="manage-key" aria-expanded=${String(this._managementKey === k.key_id)}
                        @click=${() => this._toggleManagement(k.key_id)}>${this.t(this._managementKey === k.key_id ? 'router_console.hide' : 'api_keys_page.manage')}</platform-button>` : nothing}
                </td>
                <td data-label=${this.t('api_keys_page.col_key')}><code>${k.key_prefix || k.key_id}</code></td>
                <td data-label=${this.t('api_keys_page.col_scopes')}>
                    ${policy ? html`<div class="router-access">
                        <strong>${this.t('api_key_modal.' + policy.billing_mode)} · ${policy.project_id}</strong>
                        ${k.paused && !expired ? html`<strong class="paused" role="status">
                            ${this.t('api_keys_page.paused')}
                        </strong>` : nothing}
                        <small>${this.t(expired ? 'api_key_modal.expired' : 'api_key_modal.expires')}
                            ${formatPlatformDateTime(policy.expires_at, this.platformLocale)}</small>
                        ${this._budget(k)}
                        <details>
                            <summary>${this.t('api_keys_page.access')} (${Object.keys(policy.grants).length})</summary>
                            ${Object.entries(policy.grants).map(([model, methods]) => html`
                                <div><strong>${model}</strong><small>${methods.join(' · ')}</small></div>`)}
                        </details>
                    </div>` : html`<div class="scopes-cell">
                        ${k.scopes.map(s => html`<span class="scope-tag">${s}</span>`)}
                    </div>`}
                </td>
                <td data-label=${this.t('api_keys_page.col_created')}>
                    ${formatPlatformDate(k.created_at, this.platformLocale)}
                    <small>${k.last_used ? this.t('api_keys_page.last_used') + ' · ' +
                        formatPlatformDateTime(k.last_used, this.platformLocale) : this.t('api_keys_page.unused')}</small>
                </td>
                <td class="record-controls">
                    ${this._canAdmin.value ? html`<div class="record-actions">
                        ${policy ? this._activityButton(k.key_id, policy.project_id) : nothing}
                        ${policy && !expired ? html`<button class="btn btn-ghost" data-action=${k.paused ? 'resume' : 'pause'}
                            ?disabled=${this._pause.busy}
                            @click=${() => this._pause.run({ key_id: k.key_id, revision: k.revision, paused: !k.paused })}
                        >${this.t(k.paused ? 'api_keys_page.resume' : 'api_keys_page.pause')}</button>` : nothing}
                        <button class="btn btn-ghost" @click=${() => this._rename(k)}>
                            ${this.t('api_keys_page.edit_title')}
                        </button>
                        <button class="btn btn-ghost btn-danger" @click=${() => this._revoke(k)}>
                            ${this.t('api_keys_page.revoke')}
                        </button>
                    </div>` : nothing}
                </td>
            </tr>
            ${policy && this._managementKey === k.key_id && this._canAdmin.value ? html`
                <tr><td colspan="5">${this._keyPanel(k)}</td></tr>` : nothing}
            ${policy && this._activityKey === k.key_id ? html`
                <tr><td colspan="5">${this._projectActivity(policy.project_id)}</td></tr>` : nothing}
        `;
    }

    private _routerHeader() {
        return html`
            <page-header title=${this.t('routes.product-ai-router')}></page-header>
            <nav class="workspace" aria-label=${this.t('routes.product-ai-router')}>
                ${ROUTER_WORKSPACE.map(({ key, path, titleKey }) => html`
                    <a href=${'/' + path} aria-current=${this.section === key ? 'page' : nothing}>
                        ${this.t(key === 'ai-router' ? 'router_console.overview' : titleKey)}
                    </a>`)}
            </nav>`;
    }

    private _overview() {
        const { items, loading, error } = this._projects;
        return html`
            <div class="key-modes">
                <article>
                    <h2>${this.t('router_console.start')}</h2>
                    <p>${this.t('router_console.select_method')}</p>
                    <div class="mode-actions">
                        <a class="btn btn-primary" href="/ai-router/catalog">${this.t('router_console.catalog')}</a>
                        <a href=${PROVIDER_SETTINGS_PATH}>${this.t('router_console.connections')}</a>
                    </div>
                </article>
                <article>
                    <h2>${this.t('router_console.today')}</h2>
                    ${error ? html`<p role="alert">${this.t('router_limits.load_failed')}</p>`
                        : loading ? html`<platform-empty-state loading></platform-empty-state>`
                        : items.length ? items.slice(0, 3).map(project => html`
                            <div>
                                <strong>${project.project_id}</strong>
                                <p>BYOK · ${this.t('router_limits.admitted')} · ${project.byok_admissions}</p>
                                <p>Managed · ${this.t('api_keys_page.charged')} · ${this._amount(project.managed.charged_rub)}
                                    · ${this.t('api_keys_page.held')} · ${this._amount(project.managed.held_rub)}</p>
                            </div>`)
                        : html`<p>${this.t('router_console.no_projects')}</p>`}
                    <a class="btn btn-secondary" href="/ai-router/projects">${this.t('router_console.projects')}</a>
                </article>
            </div>`;
    }

    private _keyModes() {
        return html`
            <div class="key-modes">
                ${(['byok', 'managed'] as const).map(preset => html`
                    <article>
                        <h2>${this.t('router_console.' + preset)}</h2>
                        <p>${this.t('api_key_modal.' + preset + '_hint')}</p>
                        <div class="mode-actions">
                            <platform-button variant=${preset === 'byok' ? 'primary' : 'secondary'}
                                data-mode=${preset} @click=${() => this.openModal(FrontendCreateApiKeyModal, { preset })}>
                                ${this.t('router_console.create_' + preset)}
                            </platform-button>
                            <a href=${preset === 'byok' ? PROVIDER_SETTINGS_PATH : '/billing'}>
                                ${this.t(preset === 'byok' ? 'settings_page.tab_ai_providers' : 'console_sidebar.billing')}
                            </a>
                        </div>
                    </article>
                `)}
            </div>
        `;
    }

    private _imageOptions({ method, image_parameters: parameters }: RouterProjectMethod) {
        if (!parameters || !Object.keys(parameters).length) return nothing;
        return html`<details class="image-options">
            <summary>${this.t(method === 'images/edits' ? 'router_console.edit_options' : 'router_console.image_options')}</summary>
            <dl>${Object.entries(parameters).map(([name, rule]) => html`
                <dt>${this.t('router_console.image_' + name)}</dt>
                <dd>${rule.type === 'range' ? `${rule.min}–${rule.max}`
                    : rule.type === 'enum' ? rule.values?.join(' · ') : this.t('router_console.image_supported')}</dd>
                ${rule.min_edge == null ? nothing : html`
                    <dt>${this.t('router_console.image_min_edge')}</dt>
                    <dd>${rule.min_edge.toLocaleString(this.platformLocale)} px</dd>
                `}
                ${rule.max_pixels == null ? nothing : html`
                    <dt>${this.t('router_console.image_max_pixels')}</dt>
                    <dd>${rule.max_pixels.toLocaleString(this.platformLocale)}</dd>
                `}
            `)}</dl>
        </details>`;
    }

    private _modelCatalog() {
        const { items, loading, refreshing, error } = this._catalog;
        const busy = loading || refreshing;
        const search = routerOfferSearch(this._catalogQuery);
        const task = (method: RouterMethod) => this.t('settings_page.ai_providers.cap_' + RouterMethodGroups[method]);
        const models = items.flatMap(row => (['byok', 'managed'] as const).flatMap(preset =>
            Object.entries(row[preset]).flatMap(([model, offers]) => {
                const connections = new Map<string, { provider: string; label: string; methods: RouterProjectMethod[] }>();
                for (const offer of offers) {
                    const { provider, byok_task } = offer;
                    const key = preset === 'byok' ? providerSettingsPath(byok_task ?? null, provider) : provider;
                    const group = connections.get(key);
                    if (group) group.methods.push(offer);
                    else connections.set(key, { provider, label: offer.provider_label, methods: [offer] });
                }
                return Array.from(connections, ([connection, group]) => ({
                    project: row.project_id, preset, model, connection, ...group,
                }));
            })));
        const minimum = Number(this._catalogContext);
        const contexts = new Set<number>();
        if (minimum) contexts.add(minimum);
        const matches = models.flatMap(({ project, preset, model, provider, label, connection, methods }) => {
            if (this._catalogMode && preset !== this._catalogMode) return [];
            const available = methods.filter(({ method, context_length, publication }) => {
                if (context_length) contexts.add(context_length);
                if (minimum && (!context_length || context_length < minimum)) return false;
                if (this._catalogTask && RouterMethodGroups[method] !== this._catalogTask) return false;
                return search(project, preset, model, provider, label, method, task(method),
                    publication?.version ?? '', ...publication?.providers ?? []);
            });
            return available.length ? [{ project, preset, model, provider, label, connection, methods: available }] : [];
        });
        const guide = resolveDocumentationHref('/documentation/ai-router/', { locale: this.platformLocale.slice(0, 2) });
        return html`<section class="catalog">
            <header>
                <h2>${this.t('router_console.models')}<platform-price-chip action="model"></platform-price-chip></h2>
                <div class="catalog-actions">
                    ${this._company.value === 'system' && this._canAdmin.value
                        ? html`<a href="/ai-router/models">${this.t('console_sidebar.inference_service')}</a>` : nothing}
                    <a href=${guide}>${this.t('router_console.guide')}</a>
                    <platform-button variant="ghost" ?disabled=${busy} @click=${() => this._catalog.load()}>
                        ${this.t('router_limits.refresh')}
                    </platform-button>
                </div>
            </header>
            ${error ? html`<p role="alert">${this.t('api_key_modal.catalog_failed')}</p>`
                : busy ? html`<p role="status">${this.t('api_key_modal.catalog_loading')}</p>`
                : html`
                    ${matches.length ? html`<p>${this.t('router_console.select_method')}</p>` : nothing}
                    <platform-filter-bar pinned>
                        <platform-field slot="search" type="string" mode="edit" data-field="model-search"
                            .label=${this.t('router_console.find')} .value=${this._catalogQuery}
                            @change=${(event: CustomEvent<{value: string}>) => {
                                this._catalogQuery = event.detail.value;
                                this._catalogCount = PROJECT_PAGE_SIZE;
                            }}></platform-field>
                        <platform-field type="enum" mode="edit" data-field="model-task"
                            .label=${this.t('router_console.task')} .value=${this._catalogTask}
                            .config=${{ values: [
                                { value: '', label: this.t('router_console.all_tasks') },
                                ...[...new Set(Object.values(RouterMethodGroups))].map(value => ({
                                    value, label: this.t('settings_page.ai_providers.cap_' + value),
                                })),
                            ] }}
                            @change=${(event: CustomEvent<{value: string}>) => {
                                this._catalogTask = event.detail.value;
                                if (this._catalogTask && this._catalogTask !== 'llm_chat') this._catalogContext = '';
                                this._catalogCount = PROJECT_PAGE_SIZE;
                            }}></platform-field>
                        <platform-field type="enum" mode="edit" data-field="model-mode"
                            .label=${this.t('router_console.payer')} .value=${this._catalogMode}
                            .config=${{ values: [
                                { value: '', label: this.t('router_console.all_modes') },
                                { value: 'byok', label: this.t('router_console.byok_mode') },
                                { value: 'managed', label: this.t('router_console.managed_mode') },
                            ] }}
                            @change=${(event: CustomEvent<{value: string}>) => {
                                this._catalogMode = event.detail.value;
                                this._catalogCount = PROJECT_PAGE_SIZE;
                            }}></platform-field>
                        ${contexts.size && (!this._catalogTask || this._catalogTask === 'llm_chat') ? html`
                            <platform-field type="enum" mode="edit" data-field="model-context"
                                .label=${this.t('router_console.context_min')} .value=${this._catalogContext}
                                .config=${{ values: [
                                    { value: '', label: this.t('router_console.context_any') },
                                    ...[...contexts].sort((a, b) => a - b).map(size => ({
                                        value: String(size), label: size.toLocaleString(this.platformLocale),
                                    })),
                                ] }}
                                @change=${(event: CustomEvent<{value: string}>) => {
                                    this._catalogContext = event.detail.value;
                                    this._catalogCount = PROJECT_PAGE_SIZE;
                                }}></platform-field>` : nothing}
                    </platform-filter-bar>
                    ${matches.length ? '' : html`<div class="empty-action">
                        <p role="status">${this.t(!models.length ? 'router_console.activation'
                            : this._catalogQuery.trim() || this._catalogMode || minimum ? 'router_console.no_models' : 'router_console.no_task_models')}</p>
                        <a href=${providerSettingsPath(this._catalogTask)}>${this.t('router_console.view_connections')}</a>
                        ${this._catalogTask || this._catalogQuery || this._catalogMode || minimum ? html`
                            <platform-button variant="ghost" data-action="clear-model-search"
                                @click=${() => { this._catalogQuery = ''; this._catalogTask = ''; this._catalogMode = ''; this._catalogContext = ''; this._catalogCount = PROJECT_PAGE_SIZE; }}>
                                ${this.t('router_console.clear_search')}
                            </platform-button>` : nothing}
                    </div>`}
                    ${matches.slice(0, this._catalogCount).map(({ project, preset, model, provider, label, connection, methods }) => html`
                        <article>
                            <div>
                                <small class="origin">
                                    <span class="payer" data-mode=${preset}>${this.t('router_console.' + preset + '_mode')}</span>
                                    <span>${project}</span>
                                </small>
                                <strong>${model}</strong>
                                ${methods[0]?.publication ? html`<small>${this.t('api_key_modal.provider_choice')}</small>` : preset === 'byok'
                                    ? html`<a href=${connection} title=${provider}>${this.t('router_console.connection')} · ${label}</a>`
                                    : html`<small title=${provider}>${label}</small>`}
                                <span class="task">${[...new Set(methods.map(({ method }) => task(method)))].join(' · ')}</span>
                            </div>
                            <div class="methods">
                                ${methods.map(offer => {
                                    const { method, context_length, offer_id } = offer;
                                    return html`<div class="method">
                                        ${routerOfferTerms(this, this.platformLocale, offer, preset === 'byok')}
                                        ${context_length ? html`<small data-context=${context_length}>${this.t('router_console.context')} · ${context_length.toLocaleString(this.platformLocale)}</small>` : nothing}
                                        <platform-button variant="secondary" block data-method=${method}
                                            aria-label=${[this.t('router_console.create_' + preset), project, model, task(method), method].join(' · ')}
                                            @click=${() => this.openModal(FrontendCreateApiKeyModal, { preset, route: { project, model, method, offer_id } })}>
                                            ${method}
                                        </platform-button>
                                    </div>`;
                                })}
                            </div>
                            ${methods.map(offer => this._imageOptions(offer))}
                        </article>
                    `)}
                    ${matches.length > this._catalogCount ? html`
                        <platform-button variant="ghost" @click=${() => { this._catalogCount += PROJECT_PAGE_SIZE; }}>
                            ${this.t('router_console.more')} · ${this._catalogCount} / ${matches.length}
                        </platform-button>` : ''}
                `}
        </section>`;
    }

    private _loadActivity(project: string, id = '', cursors: string[] = []) {
        this._activityCursors = cursors;
        const cursor = cursors.at(-1);
        this._requestId = this._lookupId = id;
        void this._activity.run({
            project_id: project, ...(this._activityKey ? { key_id: this._activityKey } : {}),
            ...(id ? { operation_id: id } : {}), ...(cursor ? { cursor } : {}),
        });
    }

    private _projectActivity(project: string) {
        const { busy, error, lastResult } = this._activity;
        const rows = lastResult?.project_id === project && (lastResult.key_id ?? null) === this._activityKey
            ? lastResult.items : null;
        const history = this._activityCursors;
        const next = rows && !error && !busy && lastResult?.has_more ? lastResult.next_cursor : null;
        const id = this._requestId.trim();
        const invalid = id !== '' && !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id);
        return html`<section class="activity" aria-busy=${busy}>
            <header>
                <h3>${this.t(this._lookupId ? 'router_console.lookup_result'
                    : this._activityKey ? 'router_console.key_activity' : 'router_console.activity')}</h3>
                <platform-button variant="ghost" .disabled=${busy}
                    @click=${() => this._loadActivity(project, this._lookupId, history)}>${this.t('router_limits.refresh')}</platform-button>
            </header>
            <div class="lookup">
                <platform-field type="string" mode="edit" data-field="request-id"
                    .label=${this.t('router_console.lookup_label')} .value=${this._requestId}
                    @change=${(event: CustomEvent<{value: string}>) => { this._requestId = event.detail.value; }}></platform-field>
                <platform-button variant="secondary" data-action="lookup" .disabled=${busy || !id || invalid}
                    @click=${() => this._loadActivity(project, id)}>${this.t('router_console.lookup')}</platform-button>
                ${this._lookupId || history.length ? html`<platform-button variant="ghost" data-action="recent" .disabled=${busy}
                    @click=${() => this._loadActivity(project)}>${this.t('router_console.recent')}</platform-button>` : ''}
            </div>
            ${!this._lookupId && (history.length || next) ? html`
                <div class="mode-actions">
                    <platform-button variant="secondary" data-action="newer" .disabled=${busy || !history.length}
                        @click=${() => this._loadActivity(project, '', history.slice(0, -1))}>${this.t('router_console.newer')}</platform-button>
                    <platform-button variant="secondary" data-action="older" .disabled=${!next}
                        @click=${() => next && this._loadActivity(project, '', [...history, next])}>${this.t('router_console.older')}</platform-button>
                </div>` : ''}
            ${invalid ? html`<p role="status">${this.t('router_console.invalid_id')}</p>` : ''}
            ${error ? html`<p role="alert">${this.t('router_console.activity_error')}</p>`
                : busy || !rows ? html`<platform-empty-state loading></platform-empty-state>`
                : !rows.length ? html`<p role="status">${this.t(this._lookupId ? 'router_console.no_request'
                    : this._activityKey ? 'router_console.key_activity_empty' : 'router_console.activity_empty')}</p>
                    ${!this._archiveOpen && this._activityKey && !this._lookupId && this._activityKey !== this._keys.state.lastSecret?.key_id ? this._quickstart() : nothing}`
                : html`<p>${this.t('router_console.activity_hint')}</p>
                    <ul>${rows.map(row => html`<li>
                        <div class="receipt-head">
                            <strong>${row.model_id}</strong>
                            <strong>${this.t('api_keys_page.charged')} · ${row.charged_rub === null ? '—' : this._amount(row.charged_rub)}</strong>
                        </div>
                        <div>
                            <small><span class="receipt-state" data-state=${row.state}>${this.t('router_console.state_' + row.state)}</span>
                                · ${formatPlatformDateTime(row.created_at, this.platformLocale)}</small>
                            <small>${row.endpoint} · ${this.t('router_console.' + row.billing_mode)}</small>
                            ${row.model_selection ? html`<small data-model-selection>
                                ${this.t('router_console.model_selection', {
                                    version: row.model_selection.version, provider: row.model_selection.provider,
                                    position: String(row.model_selection.position),
                                })}
                            </small>` : nothing}
                            ${Number(row.held_rub) > 0 ? html`<small>${this.t('api_keys_page.held')} · ${this._amount(row.held_rub)}</small>` : nothing}
                            ${row.reconciled ? html`<small class="reconciled">${this.t('router_console.reconciled')}</small>` : nothing}
                            <div class="receipt-id">
                                <small>X-Request-ID · ${row.request_id}</small>
                                <platform-button variant="ghost" icon-only icon="copy" aria-label=${this.t('router_console.copy_request_id')}
                                    title=${this.t('router_console.copy_request_id')}
                                    @click=${() => this.copyToClipboard(row.request_id, {
                                        success_i18n_key: 'embed_code_modal.toast_copied',
                                        error_i18n_key: 'embed_code_modal.err_copy_failed',
                                    })}></platform-button>
                            </div>
                            ${row.request_id !== row.operation_id ? html`<small>${this.t('router_console.model_retry')} · ${row.operation_id}</small>` : ''}
                            ${row.proxy_replaced ? html`<small>${this.t('router_console.proxy_retry')}</small>` : ''}
                            ${row.request_id !== row.operation_id && this._lookupId !== row.request_id ? html`
                                <platform-button variant="ghost" data-action="attempts"
                                    @click=${() => this._loadActivity(project, row.request_id)}>
                                    ${this.t('router_console.all_attempts')}
                                </platform-button>` : ''}
                        </div>
                        <div>
                            ${this._usage(row)}
                            ${this._cacheComparison(row)}
                            ${this._calculation(row)}
                        </div>
                    </li>`)}</ul>`}
        </section>`;
    }

    private _projectList() {
        const { items, loading, refreshing, error } = this._projects;
        const busy = loading || refreshing;
        const query = items.length > PROJECT_PAGE_SIZE ? this._projectQuery.trim().toLowerCase() : '';
        const matches = query ? items.filter(item => item.project_id.toLowerCase().includes(query)) : items;

        return html`<section class="projects" aria-busy=${busy}>
            <header>
                <h2>${this.t('router_limits.heading')}</h2>
                <platform-button variant="secondary" .disabled=${busy}
                    @click=${() => { this._projects.load(); }}>
                    ${this.t('router_limits.refresh')}
                </platform-button>
            </header>
            ${!items.length && !busy && !error ? html`<p>${this.t('router_console.no_projects')}</p>` : nothing}
            ${items.length > PROJECT_PAGE_SIZE && !error ? html`
                <platform-field type="string" mode="edit" data-field="project-search"
                    .label=${this.t('router_limits.search')} .value=${this._projectQuery}
                    @change=${(event: CustomEvent<{value: string}>) => {
                        this._projectQuery = event.detail.value;
                        this._projectCount = PROJECT_PAGE_SIZE;
                    }}></platform-field>
                ${matches.length ? '' : html`<p role="status">${this.t('router_limits.no_match')}</p>`}
            ` : ''}
            ${error ? html`<p role="alert">${this.t('router_limits.load_failed')}</p>` : matches.slice(0, this._projectCount).map(item => html`
                <article data-project=${item.project_id}>
                    <div>
                        <strong>${item.project_id}</strong>
                        <small>${this.t('api_keys_page.reset')} · ${formatPlatformDateTime(item.managed.resets_at, this.platformLocale)}</small>
                        ${item.updated_at ? html`<small data-limit-change>
                            ${this.t('router_limits.updated')} · ${formatPlatformDateTime(item.updated_at, this.platformLocale)}
                            <span>${this.t('api_keys_page.actor')} · ${item.updated_by}</span>
                        </small>` : nothing}
                    </div>
                    <div>
                        <strong>${this.t('router_console.byok')}</strong>
                        <small>${this.t('router_limits.admitted')} · ${item.byok_admissions}</small>
                        <small>${item.byok_remaining === null ? this.t('router_limits.unlimited')
                            : this.t('router_limits.remaining') + ' · ' + item.byok_remaining + ' / ' + item.byok_daily_requests}</small>
                    </div>
                    <div>
                        <strong>${this.t('router_console.managed')}</strong>
                        <small>${this.t('api_keys_page.charged')} · ${this._amount(item.managed.charged_rub)}
                            · ${this.t('api_keys_page.held')} · ${this._amount(item.managed.held_rub)}</small>
                        <small>${item.managed.remaining_rub === null || item.managed_daily_limit_rub === null
                            ? this.t('router_limits.unlimited')
                            : this.t('router_limits.remaining') + ' · ' + this._amount(item.managed.remaining_rub)
                                + ' / ' + this._amount(item.managed_daily_limit_rub)}</small>
                    </div>
                    <div class="project-actions">
                        <platform-button variant="secondary" data-action="limits" .disabled=${busy}
                            @click=${() => this.openModal(RouterProjectLimitsModal, { item })}>
                            ${this.t('router_limits.edit')}
                        </platform-button>
                        <platform-button variant="ghost" data-action="activity"
                            aria-expanded=${this._activityProject === item.project_id}
                            @click=${() => {
                                this._activityProject = this._activityProject === item.project_id ? null : item.project_id;
                                if (this._activityProject) this._loadActivity(item.project_id);
                            }}>
                            ${this.t(this._activityProject === item.project_id ? 'router_console.hide' : 'router_console.activity')}
                        </platform-button>
                    </div>
                </article>
                ${this._activityProject === item.project_id ? this._projectActivity(item.project_id) : ''}`)}
            ${!error && matches.length > this._projectCount ? html`
                <platform-button variant="secondary" data-action="more-projects"
                    @click=${() => { this._projectCount += PROJECT_PAGE_SIZE; }}>
                    ${this.t('router_limits.more')} · ${this._projectCount} / ${matches.length}
                </platform-button>
            ` : ''}
        </section>`;
    }

    override render(): TemplateResult {
        const router = this.section !== 'api-keys';
        if (router && !this._canAdmin.value) {
            return html`
                <page-header title=${this.t('routes.product-ai-router')}></page-header>
                <platform-empty-state icon="lock" title=${this.t('access_page.forbidden_title')}
                    hint=${this.t('router_limits.admin')}></platform-empty-state>
            `;
        }
        const lastSecret = this._canAdmin.value ? this._keys.state.lastSecret : null;
        const issued = lastSecret && this._keys.items.find(item => item.key_id === lastSecret.key_id && (!router || item.router_policy));
        const secret = issued && lastSecret ? this._renderSecretBanner(issued, lastSecret.secret) : nothing;
        if (this.section === 'ai-router') return html`${this._routerHeader()}${secret}${this._overview()}`;
        if (this.section === 'ai-router-catalog') return html`${this._routerHeader()}${secret}${this._modelCatalog()}`;
        if (this.section === 'ai-router-projects') return html`${this._routerHeader()}${secret}${this._projectList()}`;
        const archive = router ? html`<div>
            <platform-button variant="ghost" data-action="archive" aria-expanded=${String(this._archiveOpen)}
                @click=${() => this._openArchive(this._archiveOpen ? null : 0)}>
                ${this.t(this._archiveOpen ? 'api_keys_page.back_to_keys' : 'api_keys_page.archive')}
            </platform-button>
        </div>` : nothing;
        if (router && this._archiveOpen) return html`
            ${this._routerHeader()}${secret}${archive}
            <h2>${this.t('api_keys_page.archive')}</h2>
            <div class="archive">${this._archiveList()}</div>`;
        const keys = this._keys.items.filter(item => item.router_policy ? this._canAdmin.value : !router);
        const loading = this._keys.loading;
        const query = this._keyQuery.trim().toLowerCase();
        const list = query ? keys.filter(key => [key.name, key.key_id, key.router_policy?.project_id]
            .some(value => value?.toLowerCase().includes(query))) : keys;
        return html`
            ${router ? html`${this._routerHeader()}${this._keyModes()}` : html`<page-header
                title=${this.t('api_keys_page.title')}
                subtitle=${this.t('api_keys_page.subtitle')}
            >
                ${this._canAdmin.value ? html`<platform-button slot="actions" icon="plus"
                    aria-label=${this.t('api_keys_page.create')}
                    variant="primary" @click=${this._create}></platform-button>` : nothing}
            </page-header>`}
            ${secret === nothing && this._canAdmin.value ? this._renderInfoBanner() : secret}
            ${archive}
            ${this._keys.error ? html`<div role="alert">
                ${this.t('api_keys_page.load_failed')}
                <platform-button variant="ghost" @click=${() => this._keys.load()}>${this.t('api_key_modal.retry')}</platform-button>
            </div>` : nothing}
            ${keys.length ? html`<platform-field type="string" mode="edit" input-type="search" data-field="key-search"
                .placeholder=${this.t('router_console.find_key')} .value=${this._keyQuery}
                @change=${(event: CustomEvent<{value: string}>) => { this._keyQuery = event.detail.value; }}></platform-field>`
                : nothing}
            ${query ? html`<p role="status">${list.length} / ${keys.length}
                <platform-button variant="ghost" @click=${() => { this._keyQuery = ''; }}>
                    ${this.t('router_console.clear_search')}</platform-button></p>` : nothing}
            ${loading && keys.length === 0
                ? html`<platform-empty-state loading></platform-empty-state>`
                : list.length === 0
                    ? query || this._keys.error ? nothing : this._renderEmpty()
                    : html`
                        <table class="records-table">
                            <thead><tr>
                                <th>${this.t('api_keys_page.col_name')}</th>
                                <th>${this.t('api_keys_page.col_key')}</th>
                                <th>${this.t('api_keys_page.col_scopes')}</th>
                                <th>${this.t('api_keys_page.col_created')}</th>
                                <th></th>
                            </tr></thead>
                            <tbody>
                                ${list.map((k) => this._renderRow(k))}
                            </tbody>
                        </table>
                    `
            }
        `;
    }
}

customElements.define('frontend-api-keys-page', FrontendApiKeysPage);
