import { css, html, nothing } from 'lit';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { outlinedBadge } from '@platform/lib/styles/shared/badge.styles.js';
import '@platform/lib/components/platform-icon.js';

export const scopeStampStyles = css`
    [data-scope-stamp] { ${outlinedBadge} }
    [data-scope-stamp="user"] { border-color: var(--warning); }
    [data-scope-stamp="session"] { border-color: var(--info); }
`;

export function renderScopeStamp(
    attrs: unknown,
    labelFor: (scope: 'agent' | 'user' | 'session') => string,
    slot?: 'actions',
) {
    if (!isPlainRecord(attrs)) return nothing;
    const { scope } = attrs;
    if (scope !== 'agent' && scope !== 'user' && scope !== 'session') return nothing;
    const label = labelFor(scope);
    const detail = scope === 'user' ? attrs.subject_user_id : scope === 'session' ? attrs.session_id : null;
    const icon = scope === 'user' ? 'user' : scope === 'session' ? 'clock' : 'users';
    return html`<span slot=${slot ?? nothing} data-scope-stamp=${scope}
        title=${typeof detail === 'string' && detail.length > 0 ? detail : label}>
        <platform-icon name=${icon} size="12"></platform-icon>${label}
    </span>`;
}
