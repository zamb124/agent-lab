import { cardFrame } from '@platform/lib/styles/shared/glass.styles.js';
import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { sectionCaption } from '@platform/lib/styles/shared/records.styles.js';
import { userTypeahead } from '../styles/networkle-shared.styles.js';
import { css, html } from 'lit';
import { filterGroupStyles, renderFilterTag } from '@platform/lib/components/filter-tag.js';

export const SUBJECT_PUBLIC = 'public';
export const SUBJECT_USER = 'user';
export const SUBJECT_COMPANY = 'company';
export const ROLE_VIEWER = 'viewer';
const roles = [ROLE_VIEWER, 'editor', 'admin'] as const;

export function grantIconName(subject: string) {
    switch (subject) {
        case SUBJECT_PUBLIC: return 'globe';
        case SUBJECT_USER: return 'user';
        case SUBJECT_COMPANY: return 'building';
        default: return 'lock';
    }
}

export const grantPickerStyles = [filterGroupStyles, css`
    ${userTypeahead}
    .field-label { ${sectionCaption} }
    .field-label + :is(.subject-cards, .grant-roles, .typeahead) { margin-block-start: var(--space-2); }
    .grant-subjects { container-type: inline-size; }
    .subject-cards {
        display: grid;
        ${responsiveColumns('auto-fit', 140)}
        gap: var(--toolbar-group-gap);
    }
    .subject-card {
        ${cardFrame}
        display: grid;
        align-content: start;
        gap: var(--space-1);
        padding: var(--space-3);
        border: 1px solid var(--networkle-stroke);
        background: var(--networkle-surface);
        color: var(--text-primary);
        font: inherit;
        text-align: start;
        cursor: pointer;
    }
    .subject-card[aria-pressed="true"] {
        --_surface-hover: var(--selection-bg);
        --_surface-hover-border: var(--accent);
        border-color: var(--accent);
        background: var(--selection-bg);
        color: var(--selection-text);
    }
    .subject-card:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; }
    .subject-title {
        display: flex;
        align-items: center;
        gap: var(--space-1);
        font-size: var(--text-sm);
        font-weight: var(--font-semibold);
    }
    .subject-title platform-icon { flex: none; }
    .subject-description { color: var(--text-secondary); font-size: var(--text-xs); }
    @container (width < 436px) {
        .subject-cards:has(> :nth-child(3)) { grid-template-columns: minmax(0, 1fr); }
        .subject-card { padding-block: var(--space-2); gap: 2px; }
    }
    .grant-roles .filter-tag { flex: 1 1 auto; }
`];

type Translate = (key: string) => string;

export function renderGrantSubjects(t: Translate, current: string, pick: (subject: string) => void,
    publicAccess: 'hidden' | 'available' | 'granted') {
    const subjects = [SUBJECT_USER, SUBJECT_COMPANY];
    if (publicAccess !== 'hidden') subjects.unshift(SUBJECT_PUBLIC);
    const label = t('grant_picker.subject_label');
    return html`<div class="grant-subjects">
        <div class="field-label">${label}</div>
        <div class="subject-cards" role="group" aria-label=${label}>
            ${subjects.map(subject => html`
                <button type="button" class="subject-card surface-action" aria-pressed=${String(current === subject)}
                    ?disabled=${subject === SUBJECT_PUBLIC && publicAccess === 'granted' && current !== subject}
                    @click=${() => pick(subject)}>
                    <span class="subject-title">
                        <platform-icon name=${grantIconName(subject)} size="16"></platform-icon>
                        ${t(`grant_picker.subject_${subject}`)}
                    </span>
                    <span class="subject-description">${t(`grant_picker.subject_${subject}_desc`)}</span>
                </button>`)}
        </div>
    </div>`;
}

export function renderGrantRoles(t: Translate, current: string, pick: (role: string) => void) {
    const label = t('grant_picker.role_label');
    return html`<div>
        <div class="field-label">${label}</div>
        <div class="filter-group grant-roles" role="group" aria-label=${label}>
            ${roles.map(role => renderFilterTag(t(`grant_picker.role_${role}`), current === role, () => pick(role)))}
        </div>
    </div>`;
}
