import { html, nothing } from 'lit';
import { isPlainRecord } from '../../events/payload.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { flowUIField, flowUIText, flowUIToolTitle } from '../utils/text.js';
import type { FlowUIClient } from '../runtime/flow-ui-client.js';
import { keyed } from 'lit/directives/keyed.js';

const reviewHints = new Map([
    ['documents_permanent_delete', 'review_permanent'], ['networkle_merge_entities', 'review_merge_hint'],
    ['wiki_delete_page', 'review_wiki_trash'], ['wiki_restore_page', 'review_wiki_restore'],
]);

function display(value: unknown, locale: string, names?: Record<string, unknown>, key = ''): string {
    const name = typeof value === 'string' ? names?.[key + ':' + value] : undefined;
    if (typeof name === 'string' && name.trim()) return name;
    if (typeof value === 'boolean') return flowUIText(locale, value ? 'review_yes' : 'review_no');
    if (Array.isArray(value) && value.every(row => typeof row === 'string')) return value.join(', ');
    if (Array.isArray(value)) return value.map(item => display(item, locale, names)).join('\n\n') || '[]';
    if (isPlainRecord(value)) {
        const entries = Object.entries(value);
        if (entries.length === 1 && entries[0]?.[0] === 'file_id') return display(entries[0][1], locale, names, 'file_id');
        return entries.map(([field, item]) => field === 'ref' && isPlainRecord(item)
            ? display(item, locale, names) : flowUIField(locale, field) + ' · ' + display(item, locale, names, field)).join('\n') || '{}';
    }
    return String(value);
}

export function renderToolReview(client: FlowUIClient, locale: string) {
    const calls = client.review;
    if (!calls || client.store.cancelling) return nothing;
    const ids = calls.map(call => String(call.arguments?.decision_id ?? ''));
    const busy = client.store.streaming || client.store.offline;
    const first = calls[0]?.arguments?.tool;
    const removing = calls.map(({ arguments: a }) =>
        a?.tool === 'sync_react_message' && isPlainRecord(a.fields) && a.fields.emoji == null);
    const destructive = calls.some(({ arguments: args }) => args?.tool === 'networkle_merge_entities'
        || (args?.tool !== 'cancel_scheduled_task' && Array.isArray(args?.effects)
            && args.effects.length === 1 && args.effects[0] === 'delete'));
    const command = calls.length > 1 ? 'review_all'
        : removing[0] ? 'review_remove_reaction'
        : first === 'mail_send' || first === 'sync_send_message' ? 'review_send' : first === 'networkle_merge_entities' ? 'review_merge'
            : first === 'sheets_clear_values' || first === 'sheets_batch_clear_values' ? 'review_clear'
            : first === 'documents_delete' || first === 'wiki_delete_page' ? 'review_trash' : destructive ? 'review_delete' : 'review_accept';
    return keyed(ids.join('/'), html`<section class="tool-review" aria-label=${flowUIText(locale, 'review_prompt')}>
        <div class="review-body" tabindex="0">
            ${calls.map(({ arguments: args }, index) => {
                const fields = args && isPlainRecord(args.fields) ? Object.entries(args.fields) : [];
                const targets = isPlainRecord(args?.targets) ? args.targets : {};
                const named = (key: string) => isPlainRecord(targets[key]) || typeof targets[key] === 'string' && targets[key].trim() !== '';
                const rank = (key: string) => named(key) ? -2
                    : ['to_addresses', 'original_name', 'title', 'name'].includes(key) ? -1
                    : ['preview_digest', 'idempotency_key'].includes(key) ? 2 : key.endsWith('_id') ? 1 : 0;
                fields.sort(([left], [right]) => rank(left) - rank(right));
                const tool = String(args?.tool);
                const hint = reviewHints.get(tool);
                const renderFields = (details: boolean) => html`<dl>${fields
                    .filter(([key, value]) => value != null && value !== '' && (named(key) || (rank(key) === 2) === details))
                    .map(([key, value]) => {
                        const target = named(key) && !details;
                        const names = targets[key];
                        return html`<dt>${flowUIField(locale, key)}</dt><dd>${details
                            ? html`<bdi>${display(value, locale)}</bdi>`
                            : target ? html`<mark data-target=${key}><bdi>${isPlainRecord(names) ? display(value, locale, names) : names}</bdi></mark>`
                                : html`<mark>${display(value, locale)}</mark>`}</dd>`;
                    })}</dl>`;
                return html`<div data-review=${tool}>
                    <strong role="status">${flowUIGlyph('info', 16)}${flowUIToolTitle(locale, tool)}</strong>
                    ${hint ? html`<small>${flowUIText(locale, hint)}</small>` : nothing}
                    ${removing[index] && calls.length > 1 ? html`<small>${flowUIText(locale, 'review_remove_reaction')}</small>` : nothing}
                    ${renderFields(false)}
                    ${fields.some(([key, value]) => (named(key) || rank(key) === 2) && !!value) ? html`<details>
                        <summary>${flowUIText(locale, 'review_details')}</summary>${renderFields(true)}
                    </details>` : nothing}
                </div>`;
            })}
        </div>
        <div class="review-actions">
            <button type="button" data-choice="reject" ?disabled=${busy} @click=${() => client.decideReview(ids, false)}>
                ${flowUIGlyph('close', 16)}${flowUIText(locale, 'review_reject')}
            </button>
            <button type="button" data-choice="accept" ?data-danger=${destructive} ?disabled=${busy || ids.some(id => !id)} @click=${() => client.decideReview(ids, true)}>
                ${flowUIGlyph('check', 16)}${flowUIText(locale, command, { count: String(calls.length) })}
            </button>
        </div>
    </section>`);
}
