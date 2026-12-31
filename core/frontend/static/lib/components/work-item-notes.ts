import { html, css, nothing, type TemplateResult } from 'lit';
import type { PlatformElement } from '../platform-element/index.js';
import { buildWorkItemFileCreateSpecJson } from '../utils/file-create-spec.js';
import './platform-markdown-editor.js';
import './platform-file-attachments.js';

import { isPlainRecord } from '../events/payload.js';
import { initialsFromName } from '../utils/hash-string.js';
import { serviceObjectUrl, workItemDestinations, type ObjectDestination, type ServiceNavigator } from '../utils/linked-objects.js';

interface WorkItemNotes {
    links?: unknown;
    navigateRelated?: ServiceNavigator | undefined;
    workItemId: string;
    layout: string;
    properties?: TemplateResult | typeof nothing;
    description: string;
    variables?: Record<string, unknown>;
    files: unknown[];
    onEdit: (value: string) => void;
    onBlur: () => void;
    onFiles: (files: unknown[]) => void;
}

const relationIcons = {
    networkle_entity: 'doc-detail', stock_transfer: 'truck', stock_location: 'pin', sync_channel: 'chat',
    flow_session: 'workflow', file: 'paperclip', work_item: 'check-square', user: 'user',
} satisfies Record<ObjectDestination['kind'], string>;

export function renderWorkItemRelations(host: PlatformElement, notes: Pick<WorkItemNotes,
    'workItemId' | 'links' | 'files' | 'navigateRelated'>) {
    const targets = workItemDestinations(notes.workItemId, notes.links, notes.files);
    if (!targets.length) return nothing;
    const counts = new Map<string, number>();
    const indexes = new Map<string, number>();
    for (const { kind } of targets) counts.set(kind, (counts.get(kind) ?? 0) + 1);
    return html`
        <section class="task-relations">
            <h4 class="section-label">${host.t('work_item.relations', null, 'platform')}</h4>
            ${targets.map(target => {
                const { kind } = target;
                const index = (indexes.get(kind) ?? 0) + 1;
                indexes.set(kind, index);
                const label = host.t(`work_item.link.${kind}`, null, 'platform');
                const content = html`
                    <span class="relation-icon"><platform-icon name=${relationIcons[kind]} size="18"></platform-icon></span>
                    <span>${label}${counts.get(kind) === 1 ? nothing : ` · ${index}`}</span>
                `;
                if (target.kind === 'work_item' || target.kind === 'file' || target.kind === 'user') {
                    return html`<button type="button" class="relation" @click=${() => host.openLinkedObject(target)}>
                        ${content}<platform-icon name="chevron-right" size="16"></platform-icon>
                    </button>`;
                }
                return html`<a class="relation" href=${serviceObjectUrl(target)} target="_blank" rel="noopener"
                    @click=${(event: MouseEvent) => {
                        if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
                        if (notes.navigateRelated?.(target)) event.preventDefault();
                    }}>${content}<platform-icon name="external-link" size="16"></platform-icon></a>`;
            })}
        </section>
    `;
}

export function renderAssigneeInitials(options: unknown[], id: string) {
    const choice = id && options.find(option => isPlainRecord(option) && option.value === id);
    if (!isPlainRecord(choice) || typeof choice.label !== 'string' || !choice.label || choice.label === id) return nothing;
    return html`<span slot="prefix" class="assignee-initials" aria-hidden="true">${initialsFromName(choice.label)}</span>`;
}

/** One editor and upload policy for the full task, side panel and linked task. */
export function renderWorkItemNotes(host: PlatformElement, notes: WorkItemNotes) {
    return html`
        <platform-markdown-editor
            variant="embed" prose ?inline-prose=${notes.layout !== 'embed'}
            .value=${notes.description}
            .enableVariables=${notes.variables !== undefined && Object.keys(notes.variables).length > 0}
            .variables=${notes.variables ?? {}}
            .label=${host.t('work_item.description_label', null, 'platform')}
            .placeholder=${host.t('work_item.empty_description', null, 'platform')}
            .showPreview=${false}
            .showHint=${false}
            .minHeight=${notes.layout === 'embed' ? 80 : 28}
            @change=${(event: CustomEvent<{ value: string }>) => notes.onEdit(event.detail.value)}
            @blur=${notes.onBlur}
        ></platform-markdown-editor>
        ${notes.properties}
        <section class="task-attachments">
            <h4 class="section-label">${host.t('work_item.section_attachments', null, 'platform')}</h4>
            <platform-file-attachments
                ?document-list=${notes.layout === 'panel'}
                .files=${notes.files}
                .uploadSpec=${buildWorkItemFileCreateSpecJson({ workItemId: notes.workItemId })}
                open-source="platform_work_item_attachments"
                @files-change=${(event: CustomEvent<{ files: unknown[] }>) => notes.onFiles(event.detail.files)}
            ></platform-file-attachments>
        </section>
        ${renderWorkItemRelations(host, notes)}
    `;
}

export const taskPanelStyles = css`
    .head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--space-2);
        padding: var(--space-4) var(--task-inset, var(--space-4)) var(--space-2);
        color: var(--text-secondary);
        flex-shrink: 0;
    }
    .head-title, .head-actions, .icon-btn {
        display: inline-flex;
        align-items: center;
        gap: var(--space-2);
    }
    .head-title { font-size: var(--text-sm); font-weight: var(--font-medium); }
    .head-actions { gap: var(--space-1); }
    .icon-btn {
        width: var(--control-height);
        height: var(--control-height);
        justify-content: center;
        background: transparent;
        border: none;
        color: inherit;
        cursor: pointer;
        border-radius: var(--radius-full);
    }
    .icon-btn:hover { background: var(--glass-tint-medium); color: var(--text-primary); }
    .icon-btn:focus-visible { outline: 2px solid var(--accent); }
    @media (pointer: coarse) {
        .icon-btn { width: var(--control-min-tap-target); height: var(--control-min-tap-target); }
    }
    .task-relations {
        border-top: 1px solid var(--border-subtle);
        padding-top: var(--space-4);
    }
    .task-relations .relation {
        width: 100%;
        min-height: var(--control-min-tap-target);
        display: grid;
        grid-template-columns: auto minmax(0, 1fr) auto;
        align-items: center;
        gap: var(--space-3);
        padding: var(--space-1) var(--space-2) var(--space-1) 0;
        border: none;
        border-radius: var(--radius-md);
        background: transparent;
        color: var(--text-primary);
        font: inherit;
        font-size: var(--text-base);
        font-weight: var(--font-medium);
        text-align: start;
        text-decoration: none;
        cursor: pointer;
        overflow-wrap: anywhere;
    }
    .relation > platform-icon { color: var(--text-secondary); }
    .task-relations .relation:hover { background: var(--glass-tint-medium); }
    .relation:focus-visible { outline: 2px solid var(--accent); }
    .relation-icon {
        display: grid;
        place-items: center;
        width: var(--control-height);
        height: var(--control-height);
        border-radius: var(--radius-md);
        color: var(--accent);
        background: var(--accent-subtle);
    }
    .task-relations .section-label, .task-attachments .section-label {
        font-size: var(--text-sm);
        font-weight: var(--font-medium);
        color: var(--text-secondary);
        margin: 0 0 var(--space-2);
    }
`;

/** Let the active picker or editor handle Escape before the surrounding panel. */
export function dismissTaskPanel(event: KeyboardEvent): boolean {
    if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || event.repeat) return false;
    if (event.composedPath().some(node => node instanceof Element
        && node.matches('[aria-expanded="true"], [role="dialog"], [contenteditable="true"], input, textarea'))) return false;
    event.preventDefault();
    return true;
}

export function renderTaskPanelHeader(host: PlatformElement, expand: () => void, close?: () => void, extra: TemplateResult | typeof nothing = nothing) {
    const title = host.t('work_item.detail_title', null, 'platform');
    const open = host.t('work_item.open_full', null, 'platform');
    const dismiss = host.t('work_item.close_panel', null, 'platform');
    return html`
        <div class="head">
            <span class="head-title">
                <platform-icon name="check-square" size="18"></platform-icon>
                ${host.t('work_item.origin', null, 'platform')} · ${title}
            </span>
            <div class="head-actions">
                ${extra}
                <button type="button" class="icon-btn" @click=${expand} aria-label=${open} title=${open}>
                    <platform-icon name="expand" size="18"></platform-icon>
                </button>
                ${close ? html`<button type="button" class="icon-btn" @click=${close} aria-label=${dismiss} title=${dismiss}>
                    <platform-icon name="x" size="18"></platform-icon>
                </button>` : nothing}
            </div>
        </div>
    `;
}

export function renderTaskTitle(host: PlatformElement, value: string, onEdit: (title: string) => void, save: () => void) {
    const label = host.t('work_item.detail_title', null, 'platform');
    return html`<platform-field heading type="text" mode="edit" pill-embed
        aria-label=${label} .label=${''} .placeholder=${label} .value=${value}
        @change=${(e: CustomEvent<{value: string}>) => onEdit(e.detail.value.replace(/[\r\n]+/g, ' '))}
        @keydown=${(e: KeyboardEvent) => {
            if (e.key !== 'Enter' || e.isComposing) return;
            e.preventDefault();
            const input = e.composedPath()[0];
            if (input instanceof HTMLTextAreaElement) input.blur();
        }}
        @focusout=${save}
    ></platform-field>`;
}
