/**
 * NETWORKLE domain push event-type constants (slash-канон).
 *
 * Pages/modals импортируют отсюда; литералы `'networkle/…/…'` вне
 * `events/resources` / `events/types` запрещены CI
 * (`scripts/gates/backend/platform_events.py`).
 */

export const NETWORKLE_CATALOG_CHANGED = 'networkle/catalog/changed';
export const NETWORKLE_NOTE_UPDATED = 'networkle/note/updated';
export const NETWORKLE_TASK_UPDATED = 'networkle/task/updated';
export const NETWORKLE_DAILY_SUMMARY_UPDATED = 'networkle/daily_summary/updated';
export const NETWORKLE_PERIOD_SUMMARY_UPDATED = 'networkle/period_summary/updated';
export const NETWORKLE_SUGGEST_UPDATED = 'networkle/suggest/updated';
