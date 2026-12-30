/** Обычная ссылка позволяет скопировать адрес и открыть чат без вызова window.open. */
import {html, nothing} from 'lit';
import {buildServiceEntryUrl, currentServiceId} from '../utils/build-service-entry-url.js';
import {supportSearch, type SupportTopic} from '../utils/linked-objects.js';
import {isStandaloneOrNativeAppShell} from '../utils/native-app-shell.js';
import {renderMenuIcon} from './platform-icon.js';

export function renderSupportLink(label: string, options: {
    className?: string; icon?: string; topic?: SupportTopic; personal?: boolean; closeMenu?: () => void;
} = {}) {
    const href = buildServiceEntryUrl('sync') + '/support' + supportSearch(currentServiceId(), options.personal, options.topic);
    return html`<a href=${href} target=${isStandaloneOrNativeAppShell() ? '_self' : '_blank'} rel="noopener noreferrer"
        class=${options.className ?? nothing} title=${label} aria-label=${label}
        data-menu-action=${options.closeMenu ? 'support' : nothing} @click=${options.closeMenu ?? nothing}>
        ${options.icon && options.closeMenu ? renderMenuIcon(options.icon) :
            options.icon ? html`<platform-icon name=${options.icon} size="18"></platform-icon>` : nothing}
        <span class="menu-item-label">${label}</span>
    </a>`;
}
