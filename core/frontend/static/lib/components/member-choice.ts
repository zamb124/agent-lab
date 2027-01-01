import { css, html } from 'lit';
import { memberPanelStyles } from '../styles/shared/records.styles.js';
import './platform-user-chip.js';
import './platform-icon.js';

export const memberChoiceStyles = css`
    ${memberPanelStyles}
    .member-row { cursor: pointer; }
    .member-row:hover { background: var(--glass-solid-medium); }
    .member-row:has(:checked) { background: var(--accent-subtle); }
    .member-row:has(:focus-visible) { outline: var(--focus-outline); outline-offset: -2px; }
    .member-row .form-checkbox { position: relative; }
    .member-row input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; }
    .member-row input:not(:checked) + platform-icon { visibility: hidden; }
`;

export function memberChoice(
    member: { user_id?: unknown; name?: unknown; email?: unknown },
    selected: (id: string) => boolean,
    toggle: (id: string) => void,
) {
    const id = member.user_id;
    if (typeof id !== 'string' || !id.trim()) return null;
    const label = [member.name, member.email].find(value => typeof value === 'string' && value.trim()) ?? id;
    return html`
        <label class="member-row">
            <span class="form-checkbox">
                <input type="checkbox" aria-label=${label} .checked=${selected(id)}
                    @change=${() => toggle(id)}
                    @keydown=${(event: KeyboardEvent) => {
                        if (event.key !== 'Enter') return;
                        event.preventDefault();
                        if (!event.repeat) (event.currentTarget as HTMLInputElement).click();
                    }}>
                <platform-icon name="check" size="14" aria-hidden="true"></platform-icon>
            </span>
            <platform-user-chip user-id=${id} size="md" .interactive=${false}></platform-user-chip>
        </label>
    `;
}
