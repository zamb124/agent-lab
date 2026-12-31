import { css, html, nothing } from 'lit';
import type { UserAvatar } from '@platform/lib/components/user-avatar.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { ChannelRead } from '@platform/lib/events/wire/sync.gen.js';
import { syncChannelPlaceholderCollection } from '../../_helpers/sync-channel-placeholder-collection.js';
import { resolveDisplayName, supportIdentity } from '../../_helpers/sync-id-resolvers.js';
import { findCompanyMember, isOnline } from '../../_helpers/sync-presence.js';
import { supportAvatar } from './sync-channel-display.js';

export function chatPerson(value: unknown, members?: unknown) {
    if (!isPlainRecord(value) || typeof value.user_id !== 'string' || !value.user_id) return null;
    const member: Record<string, unknown> | null = members ? findCompanyMember(members, value.user_id) : value;
    const employee = value.is_flow_employee === true || member?.is_flow_employee === true;
    const avatar = typeof value.avatar_url === 'string' && value.avatar_url.trim()
        ? value.avatar_url : member?.avatar_url;
    return {
        user_id: value.user_id,
        name: resolveDisplayName(value),
        is_flow_employee: employee,
        avatar_url: typeof avatar === 'string' ? avatar : null,
        online: !employee && isOnline(member),
        lastSeen: typeof member?.last_seen_at === 'string' ? member.last_seen_at : '',
    };
}

type Person = NonNullable<ReturnType<typeof chatPerson>>;
type ProfileAction = { open: () => void; label: string };
type Translate = (key: string) => string;

export function employeeBadge(t: Translate) {
    const label = t('sidebar.employee');
    return html`<span class="employee-badge" role="img" aria-label=${label} title=${label}>
        <platform-icon name="sparkle" size="13" aria-hidden="true"></platform-icon>${t('sidebar.employee_short')}
    </span>`;
}

export function chatSubtitle(text: string | undefined, person: Person | null, t: Translate) {
    if (person?.is_flow_employee && !text) {
        return html`<div class="subtitle employee-subtitle">
            <platform-icon name="sparkle" size="14" aria-hidden="true"></platform-icon>
            <span class="employee-full">${t('sidebar.employee')}</span>
            <span class="employee-short" aria-label=${t('sidebar.employee')}>${t('sidebar.employee_short')}</span>
        </div>`;
    }
    if (!text) return nothing;
    return html`<div class="subtitle ${person?.online ? 'online' : ''}">${text}</div>`;
}

export function renderPersonAvatar(image: UserAvatar, person: Person, options: {
    profile?: ProfileAction | undefined;
    compact?: boolean;
    presence?: boolean;
} = {}) {
    const content = html`
        ${image.render(person)}
        ${person.is_flow_employee && options.compact ? html`<span class="employee-mark">
            <platform-icon name="sparkle" size="12"></platform-icon>
        </span>` : nothing}
        ${person.online && options.presence ? html`<span class="presence-dot"></span>` : nothing}
    `;
    return options.profile
        ? html`<button type="button" class="avatar" ?data-employee=${person.is_flow_employee}
            aria-label=${options.profile.label} @click=${options.profile.open}>${content}</button>`
        : html`<span class="avatar" ?data-employee=${person.is_flow_employee} aria-hidden="true">${content}</span>`;
}

export function renderChannelAvatar(
    image: UserAvatar, channel: ChannelRead, peer: Person | null, compact: boolean, profile?: ProfileAction,
) {
    const support = supportIdentity(channel);
    if (support) return supportAvatar(support);
    if (peer) return renderPersonAvatar(image, peer, { compact, presence: true, profile });
    const name = typeof channel.name === 'string' && channel.name ? channel.name : '#';
    return html`<span class="avatar" aria-hidden="true">
        ${image.renderImage(channel.channel_id, name, channel.avatar_url, syncChannelPlaceholderCollection(channel))}
    </span>`;
}

export const chatAvatarStyles = css`
    .avatar {
        display: inline-flex;
        flex: none;
        position: relative;
        box-sizing: border-box;
        align-items: center;
        justify-content: center;
        width: 32px;
        height: 32px;
        padding: 0;
        border: 0;
        border-radius: var(--radius-full);
        background: var(--accent-subtle);
        color: var(--accent);
        font: var(--font-semibold) var(--text-sm) var(--font-sans);
    }
    button.avatar { cursor: pointer; }
    button.avatar:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
    .avatar.pastel-initials {
        background: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-bg), var(--sync-pastel-avatar-l-bg));
        color: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-fg), var(--sync-pastel-avatar-l-fg));
    }
    .avatar img {
        display: block;
        width: 100%;
        height: 100%;
        object-fit: cover;
        border-radius: inherit;
    }
    .avatar[data-employee] {
        border-radius: var(--radius-brand);
        background: var(--accent-tertiary-subtle);
        box-shadow: var(--glass-shadow-subtle);
    }
    .presence-dot, .employee-mark {
        position: absolute;
        inset-inline-end: -1px;
        inset-block-end: -1px;
        box-sizing: border-box;
        border: 2px solid var(--bg-elevated);
        border-radius: var(--radius-full);
        pointer-events: none;
    }
    .presence-dot { width: 31%; height: 31%; background: var(--success); }
    .employee-mark {
        display: grid;
        place-items: center;
        width: 19px;
        height: 19px;
        inset-inline-end: -4px;
        inset-block-end: -4px;
        background: var(--accent);
        color: var(--text-on-accent);
    }
    .employee-mark platform-icon, .employee-subtitle platform-icon, .employee-badge platform-icon { flex: none; }
    .employee-badge {
        display: inline-flex;
        align-items: center;
        vertical-align: middle;
        flex: none;
        gap: 2px;
        padding: 0 var(--space-1);
        border: 1px solid color-mix(in srgb, currentColor 16%, transparent);
        border-radius: var(--radius-full);
        background: linear-gradient(110deg, var(--accent-tertiary-subtle), color-mix(in srgb, var(--accent) 6%, transparent));
        color: color-mix(in srgb, var(--accent) 80%, var(--text-primary));
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        line-height: 1.4;
    }
    .subtitle.employee-subtitle {
        display: flex;
        align-items: center;
        gap: var(--space-1);
        color: var(--accent);
        font-weight: var(--font-medium);
    }
    .employee-short { display: none; }
    @container identity (max-width: 116px) {
        .employee-subtitle .employee-full { display: none; }
        .employee-subtitle .employee-short { display: inline; }
    }
    .employee-subtitle span {
        white-space: nowrap;
        text-overflow: ellipsis;
        overflow: hidden;
    }
`;
