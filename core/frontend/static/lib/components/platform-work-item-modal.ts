import { html, nothing, type PropertyValues } from 'lit';
import { workItemScope } from '../base/work-item-lookup.js';
import { PlatformModal } from './glass-modal.js';
import { registerModalKind } from '../utils/modal-registry.js';
import { buildWorkItemUrl } from '../utils/work-item-deeplink.js';
import './platform-work-item-detail.js';

class PlatformWorkItemModal extends PlatformModal {
    static modalKind = 'platform.work_item';
    static i18nNamespace = 'platform';
    static override properties = {
        ...PlatformModal.properties,
        workItemId: { type: String },
        source: { type: String },
    };
    declare workItemId: string;
    declare source: string;

    private readonly scope = this.select(workItemScope);
    private openedFor?: string;

    constructor() {
        super();
        this.source = '';
        this.size = 'lg';
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.openedFor ??= this.scope.value;
    }

    protected override updated(changed: PropertyValues): void {
        super.updated(changed);
        if (this.open && this.scope.value !== this.openedFor) {
            this.close();
        }
    }

    override renderHeader() {
        return this.t('work_item.detail_title');
    }

    override renderHeaderActions() {
        return html`<a class="header-btn" target="_blank" rel="noopener"
            href=${buildWorkItemUrl(this.workItemId, { from: this.source })}
            title=${this.t('work_item.open_in_tasks')} aria-label=${this.t('work_item.open_in_tasks')}>
            <platform-icon name="external-link" size="18"></platform-icon>
        </a>`;
    }

    override renderBody() {
        if (this.scope.value !== this.openedFor) return nothing;
        return html`<platform-work-item-detail layout="embed" work-item-id=${this.workItemId}></platform-work-item-detail>`;
    }
}

customElements.define('platform-work-item-modal', PlatformWorkItemModal);
registerModalKind(PlatformWorkItemModal.modalKind, 'platform-work-item-modal');
