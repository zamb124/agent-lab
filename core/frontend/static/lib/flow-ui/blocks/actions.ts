/** Действия: button (ui-action), link (страница или внешний URL), suggested_prompts (текстовый ход). */

import { platformAbsoluteUrl } from '../../events/effects/embed-request-helpers.js';
import { html, nothing } from 'lit';
import { isPlainRecord } from '../../events/payload.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { blockText as text, blockUrl } from '../runtime/templating.js';
import type { FlowUiBlockRenderer, FlowUiRenderContext } from '../runtime/flow-ui-store.js';

function buttonActionName(action: unknown): string | null {
    const name = isPlainRecord(action) ? action.name : null;
    return typeof name === 'string' ? name : null;
}

function actionUrl(ctx: FlowUiRenderContext, template: unknown): string | null {
    const url = blockUrl(ctx, template);
    return ctx.personalWorkspace && url?.startsWith('/') && !url.startsWith('//')
        ? platformAbsoluteUrl(url, ctx.platformUiOrigin) : url;
}

export const ACTION_BLOCKS: Readonly<Record<string, FlowUiBlockRenderer>> = Object.freeze({
    button(block, ctx) {
        const label = text(ctx, block.label);
        if (label === null) return nothing;
        const name = buttonActionName(block.action);
        const decision = name === 'apply_pending_action' ? 'check' : name === 'reject_pending_action' ? 'close' : null;
        if (decision) {
            if (!isPlainRecord(block.action) || !isPlainRecord(block.action.payload)) return nothing;
            const id = block.action.payload.pending_action_id;
            if (typeof id !== 'string' || !id) return nothing;
            const status = ctx.store.localState('decision:' + id).status;
            if (status === 'applied' || status === 'rejected' || status === 'sending') return nothing;
        }
        const pageId = block.page_id;
        const url = (pageId || block.action) ? null : actionUrl(ctx, block.url);
        return html`<button type="button" class="fu-button" data-variant=${block.variant}
            data-action=${name ?? nothing}
            data-page-id=${pageId ?? nothing}
            ?disabled=${ctx.readonly || ctx.pending}
            @click=${() => {
                if (pageId) ctx.onNavigate(pageId);
                else if (url) ctx.onOpenUrl(url);
                else if (block.action) ctx.onAction(block, block.action);
            }}>${decision ? flowUIGlyph(decision) : nothing}${label}</button>`;
    },

    link(block, ctx) {
        const label = text(ctx, block.label);
        if (label === null) return nothing;
        if (block.page_id !== null) {
            return html`<button type="button" class="fu-link" data-page-id=${block.page_id}
                @click=${() => ctx.onNavigate(block.page_id)}>${label}</button>`;
        }
        const url = actionUrl(ctx, block.url);
        if (url === null || url === '') return nothing;
        return html`<a class="fu-link" href=${url} target="_blank" rel="noopener noreferrer"
            @click=${(event: Event) => { event.preventDefault(); ctx.onOpenUrl(url); }}>${label}</a>`;
    },

    suggested_prompts(block, ctx) {
        const items = (Array.isArray(block.items) ? block.items : [])
            .map((item: unknown) => text(ctx, item))
            .filter((item: string | null): item is string => item !== null && item !== '');
        if (items.length === 0) return nothing;
        return html`<div class="fu-prompts">
            ${items.map((item) => html`<button type="button" ?disabled=${ctx.readonly || ctx.pending}
                @click=${() => ctx.onPrompt(item)}>${item}</button>`)}
        </div>`;
    },
});
