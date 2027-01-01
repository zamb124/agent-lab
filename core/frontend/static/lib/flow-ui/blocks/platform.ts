import '../../components/platform-work-item-picker.js';
import { renderContextProgress } from '../../components/llm/context-progress.js';
import { isPlainRecord } from '../../events/payload.js';
import { keyed } from 'lit/directives/keyed.js';
import { repeat } from 'lit/directives/repeat.js';
import { html, nothing } from 'lit';
import { flowUIMediaSrc, resolveAgentIdentityImageSrc } from '../runtime/agent-identity-image.js';
import { memoryEntity } from './memory.js';
import { memoryBanksOfInterface } from '../runtime/memory-activity.js';
import { taskActivity, type FlowUiActivityItem } from '../runtime/conversation.js';
import { shown, blockText as text, blockUrl } from '../runtime/templating.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { flowUISkillTitle, flowUIText } from '../utils/text.js';
import type { FlowUiBlockRenderer } from '../runtime/flow-ui-store.js';

function initials(name: string): string {
    return name.trim().split(/\s+/).slice(0, 2).map(part => part.charAt(0).toUpperCase()).join('');
}

/** Иконка ноутбука для чипов local-инструментов: действие происходит на машине пользователя. */
const LOCAL_DEVICE_ICON = html`<svg class="devicon" viewBox="0 0 16 16" width="12" height="12" fill="none" aria-hidden="true">
    <rect x="2" y="3" width="12" height="8" rx="1.2" stroke="currentColor" stroke-width="1.3"/>
    <path d="M1 13.5h14" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>
</svg>`;

/** Иконка мозга для чипов памяти: фиолетовый brain — фирменный знак работы памяти агента. */
const MEMORY_BRAIN_ICON = html`<svg class="brain-icon" viewBox="0 0 16 16" width="13" height="13" fill="none" aria-hidden="true">
    <path d="M6.2 2.6c-1.5 0-2.7 1.2-2.7 2.7 0 .4.1.8.2 1.1-.9.6-1.5 1.6-1.5 2.8 0 1.1.5 2 1.3 2.6.1 1.4 1.3 2.6 2.8 2.6.6 0 1.2-.2 1.7-.6V2.9c-.5-.2-1.1-.3-1.8-.3z" fill="currentColor" opacity=".9"/>
    <path d="M9.8 2.6c1.5 0 2.7 1.2 2.7 2.7 0 .4-.1.8-.2 1.1.9.6 1.5 1.6 1.5 2.8 0 1.1-.5 2-1.3 2.6-.1 1.4-1.3 2.6-2.8 2.6-.6 0-1.2-.2-1.7-.6V2.9c.5-.2 1.1-.3 1.8-.3z" fill="currentColor" opacity=".55"/>
</svg>`;

export function activityChips(items: readonly FlowUiActivityItem[], locale = 'ru', iface?: unknown, phase = '') {
    const banks = memoryBanksOfInterface(iface);
    const active = items.filter(item => item.status === 'running');
    const running = active.find(item => item.kind === 'context') ?? active.at(-1);
    const failed = items.find(item => item.status === 'error');
    const attention = failed ?? items.filter(item => item.status === 'rejected'
        || item.status === 'cancelled' || item.status === 'unconfirmed' || item.status === 'waiting').at(-1);
    const captionFor = ({ label, kind, status }: FlowUiActivityItem) =>
        kind === 'error' || status === 'running' || status === 'done' ? label
            : `${label} · ${flowUIText(locale, 'tool_status_' + status)}`;
    const label = running ? captionFor(running) : phase;
    const wave = html`<span class="wave" aria-hidden="true"><i></i><i></i><i></i></span>`;
    const signal = label ? html`<span class="typing" role="status">
        ${wave}${keyed(label, html`<span class="phase">${label}</span>`)}</span>` : nothing;
    if (!items.length) return signal;
    const mark = (item: FlowUiActivityItem) => item.status === 'running' ? wave
        : item.status === 'error' ? flowUIGlyph('alert-triangle', 14)
        : item.status === 'unconfirmed' || item.status === 'waiting' ? flowUIGlyph('info', 14)
        : item.status === 'rejected' || item.status === 'cancelled' ? flowUIGlyph('close', 14)
        : item.memory || item.kind === 'memory' ? MEMORY_BRAIN_ICON
        : item.kind === 'local_tool' ? LOCAL_DEVICE_ICON : flowUIGlyph(item.kind === 'reasoning' ? 'git-branch'
            : item.kind === 'skill' ? 'list' : 'check', 14);
    const row = (item: FlowUiActivityItem) => {
        if (item === running && item.kind === 'context') return renderContextProgress(item.label, item.percent);
        const isLocal = item.kind === 'local_tool';
        const isMemory = item.kind === 'memory' || item.kind === 'memory_retain';
        const title = isLocal
            ? `${flowUIText(locale, 'local_tool_hint')}${item.detail !== '' ? `\n${item.detail}` : ''}`
            : item.detail;
        if (isMemory && item.memory) {
            const memory = item.memory;
            return html`<details class="fu-chip fu-memory-chip" data-status=${item.status} data-kind=${item.kind}>
                <summary title=${title}>${MEMORY_BRAIN_ICON}${item.label}</summary>
                <div class="memory-detail">
                    ${memory.entities.length > 0 ? html`<div class="memory-entities">
                        ${memory.entities.map((entity) => html`<div class="memory-entity">
                            <span class="entity-dot" data-type=${entity.entityType}></span>
                            ${memoryEntity(entity)}
                            ${entity.score > 0 ? html`<span class="entity-score"><span class="score-bar" style="width:${Math.round(Math.min(entity.score, 1) * 100)}%"></span></span>` : nothing}
                            ${entity.entityType !== '' ? html`<span class="entity-type">${flowUIText(locale, `memory_entity_type_${entity.entityType}`)}</span>` : nothing}
                        </div>`)}
                    </div>` : nothing}
                    <div class="memory-meta">
                        ${memory.channels.length > 0 ? html`<span class="meta-row">${memory.channels.map((c) => flowUIText(locale, `memory_channel_${c}`)).join(' · ')}</span>` : nothing}
                        ${memory.entities.length < memory.hitCount ? html`
                            <span class="meta-row">${flowUIText(locale, 'memory_detail_preview')
                                .replace('{shown}', String(memory.entities.length))
                                .replace('{total}', String(memory.hitCount))}</span>` : nothing}
                        ${memory.durationMs > 0 ? html`<span class="meta-row">${flowUIText(locale, 'memory_detail_duration')} ${memory.durationMs} ${flowUIText(locale, 'memory_detail_ms')}</span>` : nothing}
                        ${memory.writtenCount > 0 ? html`<span class="meta-row">${flowUIText(locale, 'memory_detail_written')}: ${memory.writtenCount}</span>` : nothing}
                        ${memory.namespace !== '' ? html`<span class="meta-row">${banks.find(bank => bank.namespace === memory.namespace)?.name ?? memory.namespace}</span>` : nothing}
                    </div>
                </div>
            </details>`;
        }
        const caption = item === running ? signal : html`${mark(item)}${captionFor(item)}`;
        if (item.detail && item.kind !== 'error') {
            return html`<details class="fu-chip" data-status=${item.status} data-kind=${item.kind} ?open=${item === running}>
                <summary title=${isLocal ? flowUIText(locale, 'local_tool_hint') : nothing}>${caption}</summary>
                <pre>${item.detail}</pre></details>`;
        }
        return html`<span class="fu-chip" data-status=${item.status} data-kind=${item.kind} title=${title}>${caption}</span>`;
    };
    // Keep the current tool visible without opening all previously completed steps.
    const current = running ? html`<div class="fu-chips">${keyed(running.id, row(running))}</div>` : nothing;
    const history = running ? items.filter(item => item !== running) : items;
    if (!history.length) return current;
    const rows = repeat(history, item => `${item.kind}:${String(item.id)}`, row);
    if (!label && history.length === 1) return html`<div class="fu-chips">${rows}</div>`;
    const summary = attention ?? history.filter(item => item.kind === 'tool' || item.kind === 'local_tool').at(-1);
    return html`<details class="fu-activity" ?data-error=${!!failed}>
        <summary>${!running && phase && !attention ? signal : html`
            ${summary ? html`<span class="step-label">
                <span class="step-mark" aria-hidden="true">${mark(summary)}</span>${captionFor(summary)}
            </span>` : nothing}
            <span class="step-title"><span class="step-mark" aria-hidden="true">${flowUIGlyph('list', 14)}</span>
                ${flowUIText(locale, 'assistant_activity')}</span>`}
            <span class="step-count">${history.length}</span></summary>
        <div class="fu-chips">${rows}</div>
    </details>${attention && !running ? signal : current}`;
}

function statusTone(status: unknown): 'danger' | 'success' | 'info' {
    if (status === 'failed' || status === 'error') return 'danger';
    if (status === 'success' || status === 'completed' || status === 'finished' || status === 'loaded') return 'success';
    return 'info';
}

export const PLATFORM_BLOCKS: Readonly<Record<string, FlowUiBlockRenderer>> = Object.freeze({
    work_item_card(block, ctx) {
        if (!ctx.personalWorkspace) return nothing;
        return html`<platform-work-item-row snapshot .item=${block}
            .displayLocale=${ctx.locale} .platformOrigin=${ctx.platformUiOrigin}></platform-work-item-row>`;
    },
    work_item_picker(block, ctx) {
        if (!ctx.personalWorkspace || ctx.readonly) return nothing;
        const action = block.action;
        if (!isPlainRecord(action) || !isPlainRecord(action.payload)) {
            throw new Error('flow-ui: work item picker action required');
        }
        const payload = action.payload;
        return html`<platform-work-item-picker
            .workspace=${ctx.personalWorkspace} .displayLocale=${ctx.locale} .platformOrigin=${ctx.platformUiOrigin}
            .actionLabel=${text(ctx, block.label)} .hint=${text(ctx, block.hint)} .busy=${ctx.pending}
            .choose=${(id: string) => ctx.onAction(block, { name: action.name, payload: { ...payload, work_item_id: id } })}
        ></platform-work-item-picker>`;
    },
    conversation(block, ctx) {
        return html`<flow-ui-conversation ?editing=${ctx.editing === true} .host=${ctx.host} .settings=${block.settings} .blockId=${block.block_id}></flow-ui-conversation>`;
    },

    slot(block, ctx) {
        const title = shown(text(ctx, block.title));
        const blocks = ctx.slots[String(block.block_id)];
        const filled = Array.isArray(blocks) && blocks.length > 0;
        if (!filled && !ctx.editing) return title === '' ? nothing : html`<div class="fu-slot"><div class="title">${title}</div></div>`;
        return html`<div class="fu-slot" data-slot-id=${block.block_id}>
            ${title !== '' ? html`<div class="title">${title}</div>` : ''}
            ${filled ? ctx.renderBlocks?.(blocks) : html`<div class="fu-slot-empty">${flowUIText(ctx.locale, 'slot_empty')}</div>`}
        </div>`;
    },

    agent_identity(block, ctx) {
        const fromBlock = shown(text(ctx, block.title));
        const fromFlow = typeof ctx.flowIdentity?.title === 'string' ? ctx.flowIdentity.title.trim() : '';
        const title = fromBlock !== '' ? fromBlock : fromFlow;
        const src = resolveAgentIdentityImageSrc({
            imageUrl: typeof block.image_url === 'string' ? block.image_url : null,
            flowIdentity: ctx.flowIdentity,
            platformUiOrigin: ctx.platformUiOrigin,
        });
        return html`<div class="fu-identity"><img src=${src} alt="">${title !== '' ? html`<span class="title">${title}</span>` : ''}</div>`;
    },

    avatar(block, ctx) {
        const name = text(ctx, block.name);
        if (name === null) return nothing;
        const imageUrl = shown(blockUrl(ctx, block.image_url));
        return html`<span class="fu-avatar">
            ${imageUrl !== '' ? html`<img src=${flowUIMediaSrc(ctx.platformUiOrigin, imageUrl)} alt="">` : html`<span class="initials">${initials(name)}</span>`}
            <span>${name}</span>
        </span>`;
    },

    run_trace(block, ctx) {
        return html`<flow-ui-run-trace .tasks=${ctx.store.orderedTasks()} .locale=${ctx.locale}></flow-ui-run-trace>`;
    },

    tool_activity(block, ctx) {
        const task = ctx.store.task(ctx.store.activeTaskId);
        if (!task) return ctx.editing ? html`<div class="fu-slot-empty">${flowUIText(ctx.locale, 'tool_activity_empty')}</div>` : nothing;
        const items = taskActivity(task, {
            tool_calls: block.display === 'detailed' ? 'detailed' : 'compact', errors: 'detailed',
        }, ctx.locale);
        return items.length === 0 ? nothing : activityChips(items, ctx.locale);
    },

    browser_preview(block, ctx) {
        const url = blockUrl(ctx, block.url);
        if (url === null || url === '') return nothing;
        const title = shown(text(ctx, block.title)) || flowUIText(ctx.locale, 'browser_preview_title');
        const screenshot = shown(blockUrl(ctx, block.screenshot_url));
        return html`<div class="fu-card fu-preview" data-status=${block.status}>
            <div class="head"><span>${title}</span><span class="fu-status" data-tone=${statusTone(block.status)}>${flowUIText(ctx.locale, `browser_status_${block.status}`)}</span></div>
            ${screenshot !== '' ? html`<img src=${flowUIMediaSrc(ctx.platformUiOrigin, screenshot)} alt="" loading="lazy"
                style="cursor:zoom-in" @click=${() => ctx.host.openBrowserPreview({ url, title, status: block.status })}
                @error=${(event: Event) => { (event.target as HTMLImageElement).style.display = 'none'; }}>` : ''}
        </div>`;
    },

    skill_activity(block, ctx) {
        const title = text(ctx, block.title);
        if (title === null) return nothing;
        const status = block.status === 'loading' ? 'running' : (block.status === 'failed' ? 'error' : 'done');
        return html`<div class="fu-chips"><span class="fu-chip" data-kind="skill" data-status=${status} data-agent-skill-id=${block.agent_skill_id}>
            ${flowUISkillTitle(ctx.locale, String(block.agent_skill_id), title)}
        </span></div>`;
    },

    action_preview(block, ctx) {
        const title = text(ctx, block.title);
        const summary = text(ctx, block.summary);
        if (title === null || summary === null) return nothing;
        const params = isPlainRecord(block.parameters) ? block.parameters : {};
        const changes = params.changes ?? params.flow_changes;
        const entries = Object.entries(isPlainRecord(changes) ? changes : params).filter(([key]) => key !== 'pending_action_id');
        const previous = isPlainRecord(changes) && isPlainRecord(params.previous) ? params.previous : {};
        const field = (key: string) => key === 'code' ? flowUIText(ctx.locale, 'decision_code')
            : ['name', 'description', 'namespace', 'note_date', 'tags', 'variables', 'prompt'].includes(key)
                ? flowUIText(ctx.locale, 'decision_field_' + key) : key.replaceAll('_', ' ');
        const id = params.pending_action_id;
        const status = typeof id === 'string' ? ctx.store.localState('decision:' + id).status : undefined;
        const settled = status === 'applied' || status === 'rejected' || status === 'sending';
        return html`<div class="fu-card" data-card="action_preview">
            <div class="head"><span>${title}</span>${settled ? nothing : html`<span class="fu-badge" data-tone="info">${flowUIText(ctx.locale, 'action_preview_label')}</span>`}</div>
            ${settled ? html`<span class="fu-status" role="status" data-tone=${status === 'applied' ? 'success' : 'info'}>${flowUIText(ctx.locale, 'decision_' + status)}</span>`
                : html`<p>${status === 'failed' ? flowUIText(ctx.locale, 'decision_failed') : summary}</p>`}
            ${entries.length > 0 ? html`<dl>${entries.map(([key, value]) => html`<dt>${field(key)}</dt><dd>${key === 'code' || typeof value === 'object'
                ? html`<details><summary>${flowUIText(ctx.locale, 'decision_details')}</summary><pre class="fu-code">${typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</pre></details>`
                : !id ? String(value) : html`${typeof previous[key] === 'string' ? html`<del>${previous[key]}</del>` : nothing}
                    <ins>${key === 'namespace' && value === 'default' ? flowUIText(ctx.locale, 'decision_field_default_space') : String(value)}</ins>`}</dd>`)}</dl>` : ''}
        </div>`;
    },

    action_result(block, ctx) {
        const title = text(ctx, block.title);
        const summary = text(ctx, block.summary);
        if (title === null || summary === null) return nothing;
        return html`<div class="fu-card" data-card="action_result" data-status=${block.status}>
            <div class="head"><span>${title}</span><span class="fu-status" data-tone=${statusTone(block.status)}>${flowUIText(ctx.locale, `action_status_${block.status}`)}</span></div>
            ${summary !== '' ? html`<p>${summary}</p>` : ''}
        </div>`;
    },

    reflection(block, ctx) {
        const value = text(ctx, block.text);
        if (value === null || value === '') return nothing;
        const tone = block.tone === 'warning' || block.tone === 'error' ? block.tone : 'success';
        const detail = typeof block.detail === 'string' ? text(ctx, block.detail) : null;
        return html`<div class="fu-reflection" data-tone=${tone}>
            <div class="fu-reflection-verdict">${value}</div>
            ${detail !== null && detail !== '' ? html`<div class="reflection-detail">${detail}</div>` : nothing}
        </div>`;
    },

    agent_plan(block) {
        return html`<platform-agent-plan .plan=${block.plan}></platform-agent-plan>`;
    },

    activity(block, ctx) {
        const title = text(ctx, block.title);
        const detail = text(ctx, block.detail);
        if (title === null || detail === null) return nothing;
        const status = block.status === 'running' ? 'running' : (block.status === 'failed' ? 'error' : 'done');
        return html`<div class="fu-chips"><span class="fu-chip" data-kind="activity" data-status=${status}>
            ${status === 'error' ? flowUIGlyph('alert-triangle', 12, ctx.platformUiOrigin) : ''}
            ${title}${detail !== '' ? html`<span class="detail">${detail}</span>` : ''}
        </span></div>`;
    },
});
