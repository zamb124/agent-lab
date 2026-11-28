/**
 * Import Agent Skill from agentskills.io SKILL.md (preview then persist).
 */

import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import { glassStyles } from '@platform/lib/styles/shared/glass.styles.js';
import { asArray, asString, isPlainObject } from '../_helpers/flows-resolvers.js';
import { mapAgentSkillItem } from '../_helpers/agent-skill-map.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

export class FlowsAgentSkillImportModal extends PlatformFormModal {
    static modalKind = 'flows.agent_skill_import';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        onImported: { attribute: false },
        _markdown: { state: true },
        _preview: { state: true },
        _step: { state: true },
        _fileName: { state: true },
    }
    declare onImported: any;
    declare _markdown: string;
    declare _preview: ReturnType<typeof mapAgentSkillItem> | null;
    declare _step: string;
    declare _fileName: string;
;

    static override styles: CSSResultGroup = [
        ...(PlatformFormModal.styles ? [PlatformFormModal.styles] : []),
        glassStyles,
        css`
            .stack {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .hint {
                margin: 0;
                font-size: var(--text-xs);
                color: var(--text-secondary);
                line-height: 1.4;
            }
            .preview {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border-radius: var(--radius-md);
                background: var(--bg-elevated);
                border: 1px solid var(--border-subtle);
            }
            .preview-row {
                display: flex;
                flex-direction: column;
                gap: 2px;
            }
            .preview-label {
                font-size: 11px;
                font-weight: 600;
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }
            .preview-value {
                font-size: var(--text-sm);
                color: var(--text-primary);
                white-space: pre-wrap;
                word-break: break-word;
            }
            .file-row {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-2);
            }
            .file-row input[type='file'] {
                display: none;
            }
            .file-name {
                font-size: var(--text-xs);
                color: var(--text-secondary);
                font-family: var(--font-mono);
            }
            .import-error {
                display: flex;
                align-items: flex-start;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--error) 14%, transparent);
                color: var(--error);
                font-size: var(--text-sm);
                line-height: 1.35;
            }
        `,
    ];
    private _importOp: OpController;
    private _skills: ResourceController;
    private _ignoredImportRequestId: string | null;

    constructor() {
        super();
        this.size = 'lg';
        this.onImported = null;
        this._markdown = '';
        this._preview = null;
        this._step = 'paste';
        this._fileName = '';
        this._ignoredImportRequestId = null;
        this._importOp = this.useOp('flows/agent_skill_import');
        this._skills = this.useResource('flows/agent_skills');
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('open') && this.open) {
            this._markdown = '';
            this._preview = null;
            this._step = 'paste';
            this._fileName = '';
            this.isDirty = false;
            this._ignoredImportRequestId = this._importOp.lastRequestId;
        }
    }

    _importFailure(): string | null {
        const requestId = this._importOp.lastRequestId;
        if (requestId === null || requestId === this._ignoredImportRequestId) {
            return null;
        }
        const message = this._importOp.error;
        if (message === null) {
            return null;
        }
        if (message.length === 0) {
            throw new Error('flows-agent-skill-import-modal: import failure message required');
        }
        return message;
    }

    _renderImportError() {
        const message = this._importFailure();
        if (message === null) {
            return nothing;
        }
        return html`
            <div class="import-error" role="alert">
                <platform-icon name="alert-circle" size="16"></platform-icon>
                <span>${message}</span>
            </div>
        `;
    }

    override renderHeader() {
        return html`<h3>${this.t('agent_skill_import_modal.title')}</h3>`;
    }

    async _onFile(e: Event) {
        const input = e.target;
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('flows-agent-skill-import-modal: file input required');
        }
        const file = input.files === null ? undefined : input.files[0];
        if (file === undefined) return;
        const text = await file.text();
        this._markdown = text;
        this._fileName = file.name;
        this.isDirty = true;
        input.value = '';
    }

    async _previewParse() {
        if (this._markdown.trim().length === 0) return;
        const result = await this._importOp.run({
            markdown: this._markdown,
            persist: false,
        });
        if (result === null) {
            if (this._importFailure() === null) {
                throw new Error('flows-agent-skill-import-modal: import failure message required');
            }
            return;
        }
        this._preview = mapAgentSkillItem(result);
        this._step = 'preview';
    }

    async _persist() {
        if (!this._preview) return;
        const result = await this._importOp.run({
            markdown: this._markdown,
            persist: true,
        });
        if (result === null) {
            if (this._importFailure() === null) {
                throw new Error('flows-agent-skill-import-modal: import failure message required');
            }
            return;
        }
        const item = mapAgentSkillItem(result);
        this.toast('toast.agent_skill_imported', { type: 'success' });
        void this._skills.load({ limit: 200, offset: 0 });
        if (typeof this.onImported === 'function') {
            this.onImported(item);
        }
        this.closeAfterSave();
    }

    override renderBody() {
        if (this._step === 'preview' && this._preview) {
            const p = this._preview;
            const toolIds = asArray(p.tool_refs).map((ref) => isPlainObject(ref) ? asString(ref.tool_id) : '').filter((id) => id.length > 0);
            return html`
                <div class="stack">
                    <p class="hint">${this.t('agent_skill_import_modal.preview_hint')}</p>
                    <div class="preview">
                        <div class="preview-row">
                            <span class="preview-label">${this.t('agent_skills.field_id')}</span>
                            <span class="preview-value">${p.agent_skill_id}</span>
                        </div>
                        <div class="preview-row">
                            <span class="preview-label">${this.t('agent_skills.field_name')}</span>
                            <span class="preview-value">${p.name}</span>
                        </div>
                        <div class="preview-row">
                            <span class="preview-label">${this.t('agent_skills.field_description')}</span>
                            <span class="preview-value">${p.description}</span>
                        </div>
                        <div class="preview-row">
                            <span class="preview-label">${this.t('agent_skills.field_tool_refs')}</span>
                            <span class="preview-value">${toolIds.length > 0 ? toolIds.join(', ') : this.t('agent_skill_import_modal.none')}</span>
                        </div>
                        <div class="preview-row">
                            <span class="preview-label">${this.t('agent_skills.field_body')}</span>
                            <span class="preview-value">${p.body_markdown.slice(0, 400)}${p.body_markdown.length > 400 ? '…' : ''}</span>
                        </div>
                    </div>
                    ${this._renderImportError()}
                </div>
            `;
        }
        return html`
            <div class="stack">
                <p class="hint">${this.t('agent_skill_import_modal.intro')}</p>
                <div class="file-row">
                    <platform-button
                        variant="secondary"
                        density="compact"
                        @click=${(e: Event) => {
                            const host = e.currentTarget;
                            if (!(host instanceof HTMLElement)) {
                                throw new Error('flows-agent-skill-import-modal: file button required');
                            }
                            const parent = host.parentElement;
                            if (parent === null) {
                                throw new Error('flows-agent-skill-import-modal: file row required');
                            }
                            const input = parent.querySelector('input');
                            if (!(input instanceof HTMLInputElement)) {
                                throw new Error('flows-agent-skill-import-modal: file input required');
                            }
                            input.click();
                        }}
                    >
                        <platform-icon name="upload" size="14"></platform-icon>
                        ${this.t('agent_skill_import_modal.choose_file')}
                    </platform-button>
                    <input
                        type="file"
                        accept=".md,text/markdown,text/plain"
                        data-canon="composer"
                        @change=${this._onFile}
                    />
                    ${this._fileName
                        ? html`<span class="file-name">${this._fileName}</span>`
                        : nothing}
                </div>
                <platform-field
                    type="text"
                    mode="edit"
                    .label=${this.t('agent_skill_import_modal.field_markdown')}
                    .placeholder=${this.t('agent_skill_import_modal.field_markdown_placeholder')}
                    .value=${this._markdown}
                    @change=${(e: CustomEvent<unknown>) => {
                        const detail = e.detail;
                        if (detail === null || typeof detail !== 'object' || !('value' in detail) || typeof detail.value !== 'string') {
                            throw new Error('flows-agent-skill-import-modal: markdown value required');
                        }
                        this._markdown = detail.value;
                        this.isDirty = true;
                    }}
                ></platform-field>
                ${this._renderImportError()}
            </div>
        `;
    }

    override renderFooter() {
        if (this._step === 'preview') {
            return html`
                <platform-button variant="ghost" @click=${() => { this._step = 'paste'; this._preview = null; }}>
                    ${this.t('agent_skill_import_modal.back')}
                </platform-button>
                <platform-button
                    variant="primary"
                    .loading=${this._importOp.busy}
                    ?disabled=${this._importOp.busy}
                    @click=${() => this._persist()}
                >
                    ${this.t('agent_skill_import_modal.persist')}
                </platform-button>
            `;
        }
        return html`
            <platform-button variant="ghost" @click=${() => this.close()}>
                ${this.t('common.action_cancel')}
            </platform-button>
            <platform-button
                variant="primary"
                .loading=${this._importOp.busy}
                ?disabled=${this._markdown.trim().length === 0 || this._importOp.busy}
                @click=${() => this._previewParse()}
            >
                ${this.t('agent_skill_import_modal.preview')}
            </platform-button>
        `;
    }
}

customElements.define('flows-agent-skill-import-modal', FlowsAgentSkillImportModal);
registerModalKind(FlowsAgentSkillImportModal.modalKind, 'flows-agent-skill-import-modal');
