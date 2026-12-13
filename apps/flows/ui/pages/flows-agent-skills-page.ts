/**
 * Skill Library — master-detail catalog for Agent Skills.
 */

import { masterDetailStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';
import { renderLoadError } from '@platform/lib/components/platform-empty-state.js';
import { mapAgentSkillItem } from '../_helpers/agent-skill-map.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '../components/agent-skills/flows-agent-skills-list.js';
import '../components/agent-skills/flows-agent-skill-editor.js';
import '../components/agent-skills/flows-agent-skills-how-it-works.js';
import { asArray, asString, isPlainObject } from '../_helpers/flows-resolvers.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';

function eventPayload(event: PlatformEvent): Record<string, unknown> | null {
    return isPlainObject(event.payload) ? event.payload : null;
}

function eventDetail(event: Event): Record<string, unknown> | null {
    if (!(event instanceof CustomEvent) || !isPlainObject(event.detail)) return null;
    return event.detail;
}
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class FlowsAgentSkillsPage extends PlatformPage {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        _selectedId: { state: true },
        _query: { state: true },
        _selectedSkill: { state: true },
        _itemError: { state: true },
    }
    declare _selectedId: string;
    declare _query: string;
    declare _itemError: boolean;
    declare _selectedSkill: ReturnType<typeof mapAgentSkillItem> | null;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        masterDetailStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                height: 100%;
                min-height: 0;
                box-sizing: border-box;
            }
            .pane-empty {
                display: flex;
                flex-direction: column;
                justify-content: center;
                min-height: 100%;
                padding: var(--space-4);
            }
            .header-actions {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
            }
            @media (max-width: 767px) {
                .breadcrumbs-wrap {
                    padding: 0
                        var(--platform-mobile-sticky-header-padding-right)
                        0
                        var(--platform-mobile-sticky-header-padding-left);
                }
                .detail {
                    padding-bottom: var(--app-content-bottom-padding-mobile);
                }
            }
        `,
    ];
    private _skills: ResourceController;
    private _ensureSeed: OpController;

    constructor() {
        super();
        this._selectedId = '';
        this._query = '';
        this._itemError = false;
        this._selectedSkill = null;
        this._skills = this.useResource('flows/agent_skills', { autoload: false });
        this._ensureSeed = this.useOp('flows/agent_skills_ensure_seed');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this._ensureCatalog();
        this.useEvent('flows/agent_skills/removed', (event: PlatformEvent) => {
            const payload = eventPayload(event);
            const id = payload === null ? undefined : payload.agent_skill_id;
            if (typeof id === 'string' && id === this._selectedId) {
                this._selectedId = '';
                this._selectedSkill = null;
            }
        });
    }

    async _ensureCatalog() {
        await this._ensureSeed.run({});
        if (!this._ensureSeed.error) this._skills.load();
    }

    async _selectSkill(id: string) {
        if (!id) throw new Error('skills: selection requires an id');
        this._selectedId = id;
        this._selectedSkill = null;
        this._itemError = false;
        const cached = this._skills.items.find(item => item.agent_skill_id === id);
        if (cached) {
            this._selectedSkill = mapAgentSkillItem(cached);
            return;
        }
        try {
            const loaded = await this._skills.fetchItem(id);
            if (id === this._selectedId) this._selectedSkill = mapAgentSkillItem(loaded);
        } catch (error) {
            if (!(error instanceof Error)) throw error;
            if (id === this._selectedId) this._itemError = true;
        }
    }

    _onListSelect(e: Event) {
        const detail = eventDetail(e);
        const id = detail === null ? undefined : detail.agent_skill_id;
        if (typeof id === 'string') {
            void this._selectSkill(id);
        }
    }

    _onQuery(e: Event) {
        const detail = eventDetail(e);
        const query = detail === null ? undefined : detail.query;
        this._query = typeof query === 'string' ? query : '';
    }

    _openCreate() {
        this.openModal('flows.agent_skill_create', {
            onCreated: (item: ReturnType<typeof mapAgentSkillItem>) => {
                if (item && typeof item.agent_skill_id === 'string') {
                    this._onSavedItem(item);
                }
            },
        });
    }

    _openImport() {
        this.openModal('flows.agent_skill_import', {
            onImported: (item: ReturnType<typeof mapAgentSkillItem>) => {
                if (item && typeof item.agent_skill_id === 'string') {
                    this._skills.load();
                    this._onSavedItem(item);
                }
            },
        });
    }

    _onHowAction(e: Event) {
        const detail = eventDetail(e);
        const action = detail === null ? undefined : detail.action;
        if (action === 'create') {
            this._openCreate();
            return;
        }
        if (action === 'import') {
            this._openImport();
            return;
        }
        if (action === 'example') {
            this.navigate('flow_chat', { flowId: 'lara' });
        }
    }

    _onSavedItem(item: ReturnType<typeof mapAgentSkillItem>) {
        this._selectedSkill = item;
        this._selectedId = item.agent_skill_id;
        this._itemError = false;
    }

    _onSaved(e: Event) {
        const detail = eventDetail(e);
        const item = detail !== null && isPlainObject(detail.item) ? detail.item : null;
        const skillId = item === null ? undefined : item.agent_skill_id;
        if (typeof skillId === 'string') {
            this._onSavedItem(mapAgentSkillItem(item));
        }
    }

    _clearSelection() {
        this._selectedId = '';
        this._selectedSkill = null;
    }

    _onDuplicated(e: Event) {
        const detail = eventDetail(e);
        const toId = detail === null ? undefined : detail.toId;
        const skill = detail !== null && isPlainObject(detail.skill) ? detail.skill : null;
        if (typeof toId === 'string' && toId.length > 0) {
            if (skill && typeof skill === 'object') {
                this._onSavedItem(mapAgentSkillItem(skill));
                return;
            }
            void this._selectSkill(toId);
        }
    }

    override render(): TemplateResult {
        const items = asArray(this._skills.items);
        const hasSelection = typeof this._selectedId === 'string' && this._selectedId.length > 0;
        return html`
            <div class="breadcrumbs-wrap"><platform-breadcrumbs></platform-breadcrumbs></div>
            <page-header title=${this.t('agent_skills.page_title')} subtitle=${this.t('agent_skills.page_subtitle')}>
                <div slot="actions" class="header-actions">
                    <platform-button variant="secondary" density="compact" @click=${this._openImport}>
                        <platform-icon name="upload" size="16"></platform-icon>
                        ${this.t('agent_skills.action_import')}
                    </platform-button>
                    <platform-button variant="primary" density="compact" @click=${this._openCreate}>
                        <platform-icon name="plus" size="16"></platform-icon>
                        ${this.t('agent_skills.action_create')}
                    </platform-button>
                </div>
            </page-header>
            <div class="master-detail" data-selected=${String(hasSelection)}>
                <div class="master">
                    ${this._ensureSeed.error || (this._skills.error && !this._itemError) ? html`
                        ${renderLoadError(this.t('agent_skills.load_error'), this.t('flows_sidebar.retry'), this._ensureCatalog)}` : nothing}
                    ${(this._ensureSeed.error || this._skills.error) && !items.length ? nothing : html`<flows-agent-skills-list
                        .items=${items}
                        .selectedId=${this._selectedId}
                        .query=${this._query}
                        ?loading=${this._skills.loading || this._ensureSeed.busy}
                        @skills-select=${this._onListSelect}
                        @skills-query=${this._onQuery}
                    ></flows-agent-skills-list>`}
                </div>
                <div class="detail">
                    <platform-button class="detail-back" variant="ghost" density="compact" @click=${this._clearSelection}>
                        <platform-icon name="chevron-left" size="16"></platform-icon>${this.t('agent_skills.back_to_list')}
                    </platform-button>
                    ${hasSelection && !this._selectedSkill ? html`
                        <platform-empty-state ?loading=${!this._itemError} title=${this._itemError ? this.t('agent_skills.item_error') : ''}>
                            ${this._itemError ? html`<platform-button variant="secondary" @click=${() => this._selectSkill(this._selectedId)}>${this.t('flows_sidebar.retry')}</platform-button>` : nothing}
                        </platform-empty-state>` : nothing}
                    ${hasSelection && this._selectedSkill
                        ? html`
                            <flows-agent-skill-editor
                                .skill=${this._selectedSkill}
                                .catalogItems=${items}
                                @skills-saved=${this._onSaved}
                                @skills-deleted=${this._clearSelection}
                                @skills-duplicated=${this._onDuplicated}
                            ></flows-agent-skill-editor>
                        `
                        : hasSelection ? nothing : html`
                            <div class="pane-empty">
                                <flows-agent-skills-how-it-works
                                    show-actions
                                    @agent-skills-action=${this._onHowAction}
                                ></flows-agent-skills-how-it-works>
                            </div>
                        `}
                </div>
            </div>
        `;
    }
}

customElements.define('flows-agent-skills-page', FlowsAgentSkillsPage);
