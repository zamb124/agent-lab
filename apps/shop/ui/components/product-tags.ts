import { html } from 'lit';
import { renderFilterTag } from '@platform/lib/components/filter-tag.js';

const allergens = [
    'gluten', 'dairy', 'egg', 'fish', 'shellfish', 'nuts', 'peanuts',
    'soy', 'sesame', 'mustard', 'celery', 'lupin', 'molluscs', 'sulphites',
] as const;

export function toggleProductTag(selected: readonly string[], key: string): string[] {
    return selected.includes(key) ? selected.filter(value => value !== key) : [...selected, key];
}

export function renderAllergens(t: (key: string) => string, selected: readonly string[], change: (next: string[]) => void) {
    const label = t('menu.field_allergens');
    return html`
        <div class="sec-title">${label}</div>
        <div class="filter-group allergens" role="group" aria-label=${label}>
            ${allergens.map(code => renderFilterTag(t(`menu.allergen_${code}`), selected.includes(code),
                () => change(toggleProductTag(selected, code))))}
        </div>`;
}

export function badgeIcon(path: string) {
    return html`<svg viewBox="0 -960 960 960" width="14" height="14" fill="currentColor" aria-hidden="true">
        <path d=${path}></path>
    </svg>`;
}
