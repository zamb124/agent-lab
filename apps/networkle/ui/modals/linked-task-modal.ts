import { html, nothing, type PropertyValues } from 'lit';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { workItemScope } from '@platform/lib/base/work-item-lookup.js';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { buildWorkItemUrl } from '@platform/lib/utils/work-item-deeplink.js';
import '@platform/lib/components/platform-work-item-badge.js';
import '@platform/lib/components/platform-work-item-detail.js';

class NetworkleLinkedTaskModal extends PlatformModal {
    static modalKind = 'networkle.linked_task';
    static i18nNamespace = 'platform';
    static override properties = {
        ...PlatformModal.properties,
        workItemId: { type: String },
    };
    declare workItemId: string;

    private readonly scope = this.select(workItemScope);
    private openedFor?: string;

    constructor() {
        super();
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
            href=${buildWorkItemUrl(this.workItemId, { from: 'networkle' })}
            title=${this.t('work_item.open_in_tasks')} aria-label=${this.t('work_item.open_in_tasks')}>
            <platform-icon name="arrow-right" size="18"></platform-icon>
        </a>`;
    }

    override renderBody() {
        if (this.scope.value !== this.openedFor) return nothing;
        return html`<platform-work-item-detail layout="embed" work-item-id=${this.workItemId}></platform-work-item-detail>`;
    }
}

customElements.define('networkle-linked-task-modal', NetworkleLinkedTaskModal);
registerModalKind(NetworkleLinkedTaskModal.modalKind, 'networkle-linked-task-modal');

export function openLinkedTask(host: PlatformElement, workItemId: string) {
    return host.openModal(NetworkleLinkedTaskModal, { workItemId });
}

export function renderLinkedTask(host: PlatformElement, workItemId: unknown) {
    if (typeof workItemId !== 'string' || !workItemId.trim()) return nothing;
    return html`<platform-work-item-badge work-item-id=${workItemId} variant="chip" size="sm" interactive
        .showPreview=${false}
        .openItem=${(id: string) => openLinkedTask(host, id)}
        @click=${(event: Event) => event.stopPropagation()}
    ></platform-work-item-badge>`;
}
