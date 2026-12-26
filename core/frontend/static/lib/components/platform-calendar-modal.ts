import { html, nothing } from 'lit';
import { workspaceModalStyles } from '../styles/shared/workspace-modal.styles.js';
import { PlatformModal } from './glass-modal.js';
import { registerModalKind } from '../utils/modal-registry.js';
import './platform-calendar.js';

export class PlatformCalendarModal extends PlatformModal {
    static modalKind = 'platform.calendar';
    static i18nNamespace = 'calendar';
    static override styles = [PlatformModal.styles, workspaceModalStyles];

    constructor() {
        super();
        this.size = 'full';
        this._isFullscreen = true;
    }

    override renderHeader() {
        return this.t('title');
    }

    override renderBody() {
        return this.open || this.closing
            ? html`<platform-calendar dismissible @dismiss=${() => this.close()}></platform-calendar>`
            : nothing;
    }
}

customElements.define('platform-calendar-modal', PlatformCalendarModal);
registerModalKind(PlatformCalendarModal.modalKind, 'platform-calendar-modal');
