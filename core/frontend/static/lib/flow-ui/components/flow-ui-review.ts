import { html, nothing } from 'lit';
import { isPlainRecord } from '../../events/payload.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { flowUIField, flowUIText, flowUIToolTitle } from '../utils/text.js';
import type { FlowUIClient } from '../runtime/flow-ui-client.js';
import { keyed } from 'lit/directives/keyed.js';

function display(value: unknown, locale: string): string {
    if (typeof value === 'boolean') return flowUIText(locale, value ? 'review_yes' : 'review_no');
    if (Array.isArray(value) && value.every(row => typeof row === 'string')) return value.join(', ');
    if (Array.isArray(value)) return value.map(item => display(item, locale)).join('\n\n') || '[]';
    if (isPlainRecord(value)) {
        const entries = Object.entries(value);
        if (entries.length === 1 && entries[0]?.[0] === 'file_id') return String(entries[0][1]);
        return entries.map(([key, item]) => flowUIField(locale, key) + ' · ' + display(item, locale)).join('\n') || '{}';
    }
    return String(value);
}

export function renderToolReview(client: FlowUIClient, locale: string) {
    const calls = client.review;
    if (!calls || client.store.cancelling) return nothing;
    const ids = calls.map(call => String(call.arguments?.decision_id ?? ''));
    const busy = client.store.streaming || client.store.offline;
    const first = calls[0]?.arguments?.tool;
    const command = calls.length > 1 ? 'review_all' : first === 'mail_send' || first === 'sync_send_message'
        ? 'review_send' : first === 'delete_file' || first === 'wiki_delete_page' ? 'review_delete' : 'review_accept';
    const label = flowUIText(locale, 'review_prompt');
    return keyed(ids.join('/'), html`<section class="tool-review" aria-label=${label}>
        <div class="review-body" tabindex="0">
            ${calls.map(({ arguments: args }) => {
                const fields = args && isPlainRecord(args.fields) ? Object.entries(args.fields) : [];
                const rank = (key: string) => ['to_addresses', 'original_name', 'title', 'name'].includes(key) ? -1
                    : ['preview_digest', 'idempotency_key'].includes(key) ? 2 : key.endsWith('_id') ? 1 : 0;
                fields.sort(([left], [right]) => rank(left) - rank(right));
                const tool = String(args?.tool);
                return html`<div data-review=${tool}>
                    <strong role="status">${flowUIGlyph('info', 16)}${flowUIToolTitle(locale, tool)}</strong>
                    <dl>${fields.filter(([, value]) => value != null && value !== '').map(([key, value]) => html`
                        <dt>${flowUIField(locale, key)}</dt><dd><mark>${display(value, locale)}</mark></dd>`)}</dl>
                </div>`;
            })}
        </div>
        <div class="review-actions">
            <button type="button" data-choice="reject" ?disabled=${busy} @click=${() => client.decideReview(ids, false)}>
                ${flowUIGlyph('close', 16)}${flowUIText(locale, 'review_reject')}
            </button>
            <button type="button" data-choice="accept" ?disabled=${busy || ids.some(id => !id)} @click=${() => client.decideReview(ids, true)}>
                ${flowUIGlyph('check', 16)}${flowUIText(locale, command, { count: String(calls.length) })}
            </button>
        </div>
    </section>`);
}
