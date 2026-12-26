/**
 * platform.services — модалка витрины продуктов (шторка выбора сервиса).
 */

import { html, css } from 'lit';
import type { CSSResultGroup, TemplateResult } from 'lit';
import { PlatformModal } from './glass-modal.js';
import { registerModalKind } from '../utils/modal-registry.js';
import { launchFromSwitcher } from './platform-services-launcher.js';

export class PlatformServicesModal extends PlatformModal {
    static modalKind = 'platform.services';
    static i18nNamespace = 'platform';

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        css`
            :host {
                --modal-width: min(680px, calc(100vw - var(--space-6)));
            }
            :host .modal.lg,
            :host .modal {
                max-width: var(--modal-width);
            }
            :host .fullscreen-btn {
                display: none !important;
            }
        `,
    ];

    constructor() {
        super();
        this.size = 'lg';
    }

    override renderHeader(): unknown {
        return this.t('services_modal.title');
    }

    override renderBody(): TemplateResult {
        return html`
            <div class="platform-services-modal-body">
                <platform-services-launcher
                    layout="page"
                    navigate-mode="event-only"
                    @service-launch=${(event: CustomEvent<{ serviceId: string }>) => launchFromSwitcher(event, () => this.close())}
                ></platform-services-launcher>
            </div>
        `;
    }
}

customElements.define('platform-services-modal', PlatformServicesModal);
registerModalKind(PlatformServicesModal.modalKind, 'platform-services-modal');
