/**
 * WorktrackerDetailContent — title, description, properties, resolution.
 */

import { html, css, nothing } from 'lit';
import { changedValue } from '@platform/lib/styles/shared/records.styles.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { worktrackerDetailContentStyles } from '../styles/worktracker-detail.styles.js';
import { truncateWorkItemId } from '../_helpers/work-item-detail-shared.js';
import { renderWorkItemNotes, taskPanelStyles, renderTaskTitle } from '@platform/lib/components/work-item-notes.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-file-attachments.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-empty-state.js';

export class WorktrackerDetailContent extends PlatformElement {
    static i18nNamespace = 'worktracker';
    declare layout: string;
    declare titleDraft: string;
    declare previousTitle: string | null;
    declare restoringTitle: boolean;
    declare descriptionDraft: string;
    declare resolutionText: string;
    declare resolutionFiles: unknown[];
    declare attachments: unknown[];
    declare links: unknown;
    declare descriptionVariables: Record<string, unknown>;
    declare workItemId: string;
    declare loading: boolean;


    static override properties = {
        layout: { type: String },
        previousTitle: { attribute: false },
        restoringTitle: { type: Boolean, attribute: 'restoring-title' },
        titleDraft: { type: String, attribute: 'title-draft' },
        descriptionDraft: { type: String, attribute: 'description-draft' },
        resolutionText: { type: String, attribute: 'resolution-text' },
        resolutionFiles: { type: Array, attribute: false },
        links: { attribute: false },
        attachments: { type: Array, attribute: false },
        descriptionVariables: { type: Object, attribute: false },
        workItemId: { type: String, attribute: 'work-item-id' },
        loading: { type: Boolean },
    };

    static override styles = [
        PlatformElement.styles,
        worktrackerDetailContentStyles,
        taskPanelStyles,
        css`
            :host([title-updated]) platform-field[heading] {
                box-sizing: border-box;
                padding-inline: var(--space-2);
            }
            :host([title-updated]) platform-field[heading],
            :host([description-updated]) platform-markdown-editor { ${changedValue} }
            :host {
                display: block;
                min-width: 0;
                height: auto;
            }
        `,
    ];

    constructor() {
        super();
        this.layout = 'page';
        this.titleDraft = '';
        this.previousTitle = null;
        this.restoringTitle = false;
        this.descriptionDraft = '';
        this.resolutionText = '';
        this.resolutionFiles = [];
        this.attachments = [];
        this.descriptionVariables = {};
        this.workItemId = '';
        this.loading = false;
    }

    _shortId() {
        if (typeof this.workItemId !== 'string' || this.workItemId.length === 0) {
            return '';
        }
        return truncateWorkItemId(this.workItemId);
    }

    _copyId() {
        if (typeof this.workItemId !== 'string' || this.workItemId.length === 0) {
            return;
        }
        this.copyToClipboard(this.workItemId, {
            success_i18n_key: 'detail_page.id_copied',
            error_i18n_key: 'detail_page.id_copy_failed',
        });
    }

    override render() {
        const mainClass = this.layout === 'page' ? 'wt-detail-main layout-page' : 'wt-detail-main layout-panel';

        return html`
            <div class=${mainClass}>
                ${this.loading ? html`<platform-empty-state loading></platform-empty-state>` : nothing}
                <div class="wt-title-block">
                    ${renderTaskTitle(this, this.titleDraft, value => this.emit('wt-title-change', { value }),
                        () => this.emit('wt-title-blur', null))}
                    ${this.previousTitle ? html`
                        <platform-button variant="ghost" icon="rotate-ccw" density="compact" data-restore-title
                            aria-label=${this.t('detail_page.restore_title')} title=${this.previousTitle}
                            ?loading=${this.restoringTitle}
                            @click=${() => this.emit('wt-restore-title', null)}
                        ></platform-button>
                    ` : nothing}
                    ${this.layout === 'page' ? html`
                        <button
                            type="button"
                            class="wt-id-chip"
                            title=${this.workItemId}
                            @click=${() => this._copyId()}
                        >
                            ${this._shortId()}
                        </button>
                    ` : nothing}
                </div>
                ${renderWorkItemNotes(this, {
                    workItemId: this.workItemId,
                    layout: this.layout,
                    properties: html`<slot name="properties"></slot>`,
                    description: this.descriptionDraft,
                    variables: this.descriptionVariables,
                    files: this.attachments,
                    links: this.links,
                    onEdit: value => this.emit('wt-description-change', { value }),
                    onBlur: () => this.emit('wt-description-blur', null),
                    onFiles: files => this.emit('wt-attachments-change', { files }),
                })}
                ${typeof this.resolutionText === 'string' && this.resolutionText.length > 0 ? html`
                    <section class="wt-resolution">
                        <div class="wt-resolution-label">${this.t('detail_page.resolution')}</div>
                        <div class="wt-resolution-text">${this.resolutionText}</div>
                        ${Array.isArray(this.resolutionFiles) && this.resolutionFiles.length > 0 ? html`
                            <platform-file-attachments
                                readonly
                                .files=${this.resolutionFiles}
                                open-source="worktracker_resolution_files"
                            ></platform-file-attachments>
                        ` : nothing}
                    </section>
                ` : nothing}
            </div>
        `;
    }
}

customElements.define('worktracker-detail-content', WorktrackerDetailContent);
