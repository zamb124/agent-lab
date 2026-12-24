/**
 * NoteCardView — карточка заметки NETWORKLE. Один компонент, два режима через
 * свойство `mode`:
 *
 *   - `view` (default): представление только для чтения с markdown, AI-сводкой,
 *     сайдбар (задачи, связанные объекты). Вложения — из шапки (popover).
 *     Текст вложений подставляется в тело заметки на сервере при загрузке.
 *     Шапка: attachments / (десктоп) переключатель графа / edit / delete.
 *     Родитель задаёт `mobileHeaderPanel`: `'' | 'summary' | 'neighbors' | 'graph'`.
 *     При `'graph'` в основной колонке только мини-граф (в других режимах canvas не монтируется);
 *     иначе markdown на высоту колонки со скроллом у `.main`.
 *     На узком экране блок `.mobile-header-panels` рендерится только для summary/neighbors.
 *   - `edit`: inline-форма — title, описание (диктовка через platform-markdown-editor), дата, теги,
 *     аплоад вложений. Текст из файлов добавляется в описание на сервере.
 *     `entitiesResource.create` (для note === null) или
 *     `entityUpdateOp.run({ entity_id, ...EntityUpdate })` (для существующей заметки).
 *
 * Принимает:
 *   - `note: Entity | null` — заметка. null = режим создания (entity_type='note').
 *   - `card: { related_entities, relationships, attachments } | null` — данные
 *     для view-сайдбара (берутся из `networkle/entity_card`).
 *   - `relationshipTypes` — массив { type_id, name } для подписей в view.
 *   - `mode: 'view' | 'edit'` — текущий режим (для note === null
 *     автоматически 'edit').
 *   - `defaultNamespace: string` — обязателен для режима создания.
 *   - `mobileHeaderPanel` — оверлеи на мобилке и режим графа в колонке (страница заметки).
 *   - `markdownFormatting`, `markdownFormatProgress` — индикатор format Markdown (view): баннер под шапкой.
 *
 * Эмитит:
 *   - `edit-note`                — клик по карандашу в шапке view.
 *   - `delete-note`              — клик по корзине в шапке view.
 *   - `overlay-panel-toggle` { panel: 'graph' } — десктоп: переключить inline-граф (обрабатывает страница).
 *   - `entity-open` { entityId, entity_type? } — клик по связанной сущности или превью графа.
 *   - `cancel`                   — отмена в edit-режиме.
 *   - `saved` { entity }         — успешное сохранение существующей заметки.
 *   - `created` { entity }       — успешное создание новой заметки.
 *
 * Markdown: edit через `<platform-markdown-editor>`; view — `markdownToHtml` + mention chips.
 */

import { progressStyles, renderProgress } from '@platform/lib/components/progress.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import { noteActionStyles } from '../styles/note-actions.styles.js';
import { html, css, nothing, render } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { selectNetworkleSidebarOrDefaultNamespace } from '../_helpers/networkle-namespace-select.js';
import '@platform/lib/components/platform-icon.js';
import { openLinkedTask } from '../modals/linked-task-modal.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-popover.js';
import '@platform/lib/components/glass-card.js';
import '@platform/lib/components/platform-spinner.js';
import { draftId, noteAuthor, readNoteDraft, writeNoteDraft } from '../_helpers/note-draft.js';
import '@platform/lib/components/platform-button.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { NoteWritingSession, writingOffset } from './note-writing-session.js';
import { PlatformMarkdownEditor } from '@platform/lib/components/platform-markdown-editor.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { markdownToHtml } from '@platform/lib/utils/markdown.js';
import './entity-hover-preview.js';
import './networkle-related-neighbor-rows.js';
import './networkle-mini-graph.js';
import { relatedEntityCardSharedStyles } from '../styles/related-entity-card.styles.js';
import { extractNeighborEdges } from '../_helpers/neighbor-edges.js';
import { searchScorePercent, relationshipConfidencePercent } from '../_helpers/search-score-percent.js';
import {
    buildSummaryEntityLookupFromRelated,
    entityDisplayIconName,
    entityKind,
    fallbackEntityGlyph,
    resolveSummaryChipEntity,
    summaryChipUnresolvedIconName,
} from '../_helpers/related-entity-presenter.js';
import { NOTE_ROOT_ENTITY_TYPE_ID } from '../_helpers/entity-type-ids.js';
import { formatFileSize } from '@platform/lib/utils/format-file-size.js';
import { resolveFileIconKey } from '@platform/lib/utils/file-icons.js';
import { escapeHtml as _escapeHtmlCanon } from '@platform/lib/utils/escape-html.js';
import { calendarToday, formatPlatformDate, formatPlatformTime, normalizeIsoDateForField } from '@platform/lib/utils/format-platform-date.js';
import { stripOuterMarkdownCodeFence } from '@platform/lib/utils/strip-outer-markdown-fence.js';
import { buildPlatformAuxiliaryFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    PropertyValues,
    TemplateResult,
} from 'lit';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';

const ENTITIES_NAME = 'networkle/entities';
const ENTITY_UPDATE_OP = 'networkle/entity_update';
const FILE_UPLOAD_OP = 'platform/file_create';
const ATTACHMENT_UPLOAD_OP = 'networkle/attachment_upload';
const ATTACHMENT_DELETE_OP = 'networkle/attachment_delete';
const ENTITY_SEARCH_OP = 'networkle/entity_search';
const ENTITY_TYPES_NAME = 'networkle/entity_types';
const NAMESPACES_NAME = 'networkle/namespaces';
let NOTE_ATTACHMENT_INPUT_SEQ = 0;

const MENTION_REGEX = /@\[([^\]]+)\]\(([^)]+)\)/g;
const ENTITY_LINK_REGEX = /\[([^\]]+)\]\(entity:([^)]+)\)/g;

const NOTE_DATE_OPTIONS = Object.freeze({
    day: '2-digit',
    month: 'long',
    year: 'numeric',
});

const escapeHtml = _escapeHtmlCanon;

const MENTION_PLACEHOLDER_OPEN = '\u0001MENTION\u0002';
const MENTION_PLACEHOLDER_CLOSE = '\u0001/MENTION\u0002';

function _replaceMentionsWithPlaceholder(text: string): string {
    const withMentionTokens = text.replace(MENTION_REGEX, (_match: string, name: string, id: string) => {
        const normalizedId = typeof id === 'string' && id.startsWith('entity:') ? id.slice('entity:'.length) : id;
        return `${MENTION_PLACEHOLDER_OPEN}${normalizedId}\u0001${name}${MENTION_PLACEHOLDER_CLOSE}`;
    });
    return withMentionTokens.replace(ENTITY_LINK_REGEX, (_match: string, name: string, id: string) => {
        return `${MENTION_PLACEHOLDER_OPEN}${id}\u0001${name}${MENTION_PLACEHOLDER_CLOSE}`;
    });
}

function _restoreMentionsHtml(html: string): string {
    const openEsc = '\u0001MENTION\u0002';
    const closeEsc = '\u0001/MENTION\u0002';
    const re = new RegExp(`${openEsc}([^\u0001]+)\u0001([^\u0001]+)${closeEsc}`, 'g');
    return html.replace(re, (_m: string, id: string, name: string) => {
        const safeId = escapeHtml(id);
        const safeName = escapeHtml(name);
        const label = safeName.startsWith('@') ? safeName : `@${safeName}`;
        return `<span class="mention-chip" data-entity-id="${safeId}">${label}</span>`;
    });
}

function renderMarkdownToHtml(text: unknown): string {
    const normalizedMd = stripOuterMarkdownCodeFence(typeof text === 'string' ? text : '');
    const withPlaceholders = _replaceMentionsWithPlaceholder(normalizedMd);
    if (withPlaceholders.length === 0) {
        return '';
    }
    const rendered = markdownToHtml(withPlaceholders);
    return _restoreMentionsHtml(rendered);
}

function formatBytes(value: unknown): string {
    return formatFileSize(value);
}

function _resolveAttachmentIconName(filename: unknown, contentType: unknown): string {
    return resolveFileIconKey(typeof filename === 'string' ? filename : '', typeof contentType === 'string' ? contentType : '');
}


export class NetworkleNoteCardView extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        note: { attribute: false },
        card: { attribute: false },
        relationshipTypes: { attribute: false },
        mode: { type: String },
        defaultNamespace: { type: String },
        mobileHeaderPanel: { type: String },
        aiAnalyzing: { type: Boolean, attribute: 'ai-analyzing' },
        aiStatusText: { type: String, attribute: 'ai-status-text' },
        aiProgressPct: { type: Number, attribute: 'ai-progress-pct' },
        aiProgressStage: { type: String, attribute: 'ai-progress-stage' },
        aiProgressStatus: { type: String, attribute: 'ai-progress-status' },
        markdownFormatting: { type: Boolean, attribute: 'markdown-formatting' },
        markdownFormatProgress: { attribute: false },
        /** Узел в slot actions у page-header на мобилке; тулбар портится через lit render(). */
        mobileHeaderActionsHost: { attribute: false },
        _editName: { state: true },
        _editDescription: { state: true },
        _editDate: { state: true },
        _editTags: { state: true },
        _taskText: { state: true },
        _unlinkedTask: { state: true },
        _editAttachmentIds: { state: true },
        _formError: { state: true },
        _mentionOpen: { state: true },
        _mentionQuery: { state: true },
        _mentionResults: { state: true },
        _mentionLoading: { state: true },
        _mentionAnchorRect: { state: true },
        _mentionHoverEntityId: { state: true },
        _mentionHoverAnchorRect: { state: true },
        _mentionPreviewOpen: { state: true },
        _attachmentsPopoverOpen: { state: true },
        _attachmentsPopoverMode: { state: true },
        _editSubtype: { state: true },
        _editVoiceEntityId: { state: true },
        _editContextEntityId: { state: true },
        _voiceSearchQuery: { state: true },
        _voiceSearchOpen: { state: true },
        _voiceSearchResults: { state: true },
        _voiceSearchLoading: { state: true },
        _contextSearchQuery: { state: true },
        _contextSearchOpen: { state: true },
        _contextSearchResults: { state: true },
        _contextSearchLoading: { state: true },
        _voiceSearchFilteredNoMatch: { state: true },
        _contextSearchFilteredNoMatch: { state: true },
    };
    declare note: Record<string, unknown> | null;
    declare card: Record<string, unknown> | null;
    declare relationshipTypes: Record<string, unknown>[];
    declare mode: string;
    declare defaultNamespace: string;
    declare mobileHeaderPanel: string;
    declare aiAnalyzing: boolean;
    declare aiStatusText: string;
    declare aiProgressPct: number;
    declare aiProgressStage: string;
    declare aiProgressStatus: string;
    declare markdownFormatting: boolean;
    declare markdownFormatProgress: Record<string, unknown> | null;
    declare mobileHeaderActionsHost: HTMLElement | null;
    declare _editName: string;
    declare _editDescription: string;
    declare _editDate: string;
    declare _editTags: string[];
    declare _taskText: string;
    declare _unlinkedTask: { id: string; text: string } | null;
    declare _editAttachmentIds: string[];
    declare _formError: string;
    declare _mentionOpen: boolean;
    declare _mentionQuery: string;
    declare _mentionResults: Record<string, unknown>[];
    declare _mentionLoading: boolean;
    declare _mentionAnchorRect: { left: number; top: number; width: number; height: number } | null;
    declare _mentionHoverEntityId: string;
    declare _mentionHoverAnchorRect: { left: number; top: number; width: number; height: number } | null;
    declare _mentionPreviewOpen: boolean;
    declare _attachmentsPopoverOpen: boolean;
    declare _attachmentsPopoverMode: string;
    declare _editSubtype: string;
    declare _editVoiceEntityId: string;
    declare _editContextEntityId: string;
    declare _voiceSearchQuery: string;
    declare _voiceSearchOpen: boolean;
    declare _voiceSearchResults: Record<string, unknown>[];
    declare _voiceSearchLoading: boolean;
    declare _contextSearchQuery: string;
    declare _contextSearchOpen: boolean;
    declare _contextSearchResults: Record<string, unknown>[];
    declare _contextSearchLoading: boolean;
    declare _voiceSearchFilteredNoMatch: boolean;
    declare _contextSearchFilteredNoMatch: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        relatedEntityCardSharedStyles,
        noteActionStyles,
        progressStyles,
        css`
            :host {
                container: note / inline-size;
                display: block;
                width: 100%;
                height: 100%;
                min-height: 0;
                color: var(--text-primary);
                font-family: var(--font-sans);
            }

            /* ================== layout ================== */
            .layout {
                display: grid;
                grid-template-columns: minmax(0, 1fr) clamp(300px, 28%, 376px);
                gap: var(--space-6);
                width: 100%;
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }
            @container note (max-width: 960px) {
                .layout {
                    grid-template-columns: minmax(0, 1fr);
                    grid-auto-rows: max-content;
                    align-content: start;
                    gap: var(--space-4);
                    overflow-y: auto;
                }
            }

            .main {
                display: flex;
                flex-direction: column;
                min-width: 0;
                min-height: 0;
                gap: var(--space-5);
                overflow-y: auto;
                box-sizing: border-box;
                width: min(100%, 56rem);
                justify-self: center;
                padding: var(--space-3) var(--space-4);
            }
            .sidebar {
                display: flex;
                flex-direction: column;
                gap: var(--space-6);
                min-width: 0;
                overflow-y: auto;
                padding-right: var(--space-1);
            }
            @container note (max-width: 960px) {
                .main,
                .sidebar {
                    overflow: visible;
                    padding-inline: 0;
                }
            }

            /* ================== note header ================== */
            .header {
                display: flex;
                flex-wrap: wrap;
                align-items: flex-start;
                justify-content: space-between;
                gap: var(--space-4);
                position: relative;
            }
            .edit-mode .title-block {
                flex-basis: 100%;
                order: 2;
            }
            .edit-date {
                display: inline-flex;
                align-items: center;
                min-height: 48px;
                gap: var(--space-2);
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .title-block {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
                flex: 1 1 min(100%, 16rem);
            }
            .title, .title-input {
                margin: 0;
                font: 700 clamp(1.5rem, 3cqi, 2.25rem)/1.22 var(--font-sans);
                letter-spacing: -0.035em;
                color: var(--text-primary);
                overflow-wrap: anywhere;
            }
            .title, .markdown, button.empty-text { cursor: text; }
            .markdown, button.empty-text { min-height: 7rem; }
            button.empty-text { display: flex; width: 100%; align-items: flex-start; }
            .title:focus-visible, .markdown:focus-visible { outline: 2px solid var(--accent); }
            button.empty-text, .retry-write {
                background: transparent;
                border: 0;
                padding: 0;
                font: inherit;
                color: var(--text-secondary);
                text-align: start;
            }
            .form-error:has(.retry-write) {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                padding-block: var(--space-1);
                overflow-wrap: anywhere;
            }
            .retry-write {
                flex: none;
                min-height: 44px;
                color: inherit;
                font-weight: var(--font-medium);
                text-decoration: underline;
                cursor: pointer;
            }
            .note-primary-pane .description-edit-wrap { height: clamp(280px, 52dvh, 60rem); }
            .title-input {
                field-sizing: content;
                resize: none;
                max-height: 5lh;
                width: 100%;
                min-width: 0;
                min-height: 48px;
                box-sizing: border-box;
                background: transparent;
                border: none;
                border-bottom: 2px solid transparent;
                padding: 0;
            }
            @supports not (field-sizing: content) {
                .title-input { height: 2.5lh; }
            }
            .title-input::placeholder { color: var(--text-secondary); }
            .title-input:focus { outline: none; border-color: var(--accent); }
            .note-date {
                font-size: var(--text-sm);
                line-height: 1.5;
                color: var(--text-secondary);
                font-weight: 400;
            }

            .header-actions {
                display: inline-flex;
                flex-wrap: wrap;
                max-width: 100%;
                gap: var(--space-3);
                flex-shrink: 0;
                align-items: center;
            }
            .desktop-graph-toggle {
                display: none;
            }
            @media (min-width: 768px) {
                .desktop-graph-toggle {
                    display: inline-flex;
                }
            }
            .desktop-graph-toggle.active {
                background: var(--accent);
                color: var(--text-on-accent);
            }
            .mobile-header-panels {
                display: none;
            }
            /* ================== note content (markdown) ================== */
            .note-primary-pane {
                flex: 1 1 auto;
                min-height: 0;
                display: flex;
                flex-direction: column;
            }
            .note-text-scroll {
                flex: 1 1 auto;
                min-height: 0;
                max-height: none;
                overflow-x: hidden;
                overflow-y: visible;
                padding-right: var(--space-1);
                box-sizing: border-box;
            }
            .note-text-body-wrap {
                position: relative;
                min-height: 48px;
                padding-inline-end: 48px;
            }
            .note-markdown-format-btn {
                position: absolute;
                top: 0;
                right: 0;
                z-index: 2;
                width: 48px;
                height: 48px;
                padding: 0;
                border: none;
                border-radius: var(--radius-full);
                background: var(--networkle-note-action-bg);
                color: var(--text-primary);
                display: inline-flex;
                align-items: center;
                justify-content: center;
                cursor: pointer;
                box-shadow: var(--glass-shadow-subtle);
                transition: background var(--motion-duration-micro), filter var(--motion-duration-micro);
            }
            .note-markdown-format-btn:hover:not(:disabled) {
                background: var(--glass-tint-medium);
                filter: brightness(1.02);
            }
            .note-markdown-format-btn:disabled {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }
            .note-markdown-format-btn svg {
                display: block;
                flex-shrink: 0;
            }
            .note-markdown-format-banner {
                display: flex;
                align-items: flex-start;
                gap: var(--space-3);
                flex-shrink: 0;
                margin-bottom: var(--space-3);
                padding: var(--space-3) var(--space-4);
                border-radius: var(--radius-md);
                border: 1px solid var(--glass-border-medium);
                background: var(--glass-tint-medium);
                color: var(--text-primary);
            }
            .note-markdown-format-banner-main {
                flex: 1;
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .note-markdown-format-banner-head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                font-size: var(--text-sm);
                font-weight: 500;
            }
            .note-markdown-format-banner-pct {
                flex-shrink: 0;
                font-size: var(--text-xs);
                color: var(--text-secondary);
                font-weight: 600;
            }
            .note-text-scroll.markdown-format-status-active .markdown {
                opacity: 0.55;
                transition: opacity var(--motion-duration-micro);
            }
            .markdown {
                box-sizing: border-box;
                max-width: 74ch;
                color: var(--text-primary);
                font-size: var(--text-base);
                line-height: 1.75;
                font-weight: 400;
                word-break: break-word;
            }
            .markdown p {
                margin: 0 0 16px 0;
            }
            .markdown p:last-child { margin-bottom: 0; }
            .markdown h1, .markdown h2, .markdown h3, .markdown h4 {
                margin: 24px 0 8px 0;
                color: var(--text-primary);
                font-family: var(--font-sans);
            }
            .markdown h1 { font-size: 28px; line-height: 34px; }
            .markdown h2 { font-size: 24px; line-height: 30px; }
            .markdown h3 { font-size: 20px; line-height: 26px; }
            .markdown h4 { font-size: 16px; line-height: 20px; font-weight: 600; }
            .markdown ul, .markdown ol { margin: 0 0 16px 0; padding-left: 24px; }
            .markdown li { margin-bottom: 4px; }
            .markdown strong { font-weight: 700; }
            .markdown a {
                color: var(--accent);
                text-decoration: none;
                border-bottom: 1px solid currentColor;
            }
            .markdown a:hover { color: var(--accent-hover); }
            .markdown code {
                background: var(--networkle-note-input-bg);
                padding: 2px 6px;
                border-radius: 6px;
                font-family: var(--font-mono);
                font-size: 0.9em;
            }
            .markdown pre {
                background: var(--networkle-note-input-bg);
                padding: 12px 16px;
                border-radius: var(--radius-md);
                overflow-x: auto;
                margin: 0 0 16px 0;
            }
            .markdown pre code {
                background: transparent;
                padding: 0;
            }
            .markdown blockquote {
                margin: 0 0 16px 0;
                padding-left: 16px;
                border-left: 3px solid var(--accent);
                color: var(--text-secondary);
            }
            .mention-chip {
                display: inline-flex;
                align-items: center;
                padding: 2px 8px;
                margin: 0 2px;
                background: var(--networkle-note-related-violet-bg);
                color: var(--accent);
                border-radius: var(--radius-full);
                font-size: 0.95em;
                cursor: pointer;
                font-weight: 700;
                transition: filter var(--motion-duration-micro), transform var(--motion-duration-micro), background var(--motion-duration-micro);
            }
            .mention-chip:hover {
                background: color-mix(in srgb, var(--accent) 28%, transparent);
                transform: translateY(-1px);
            }

            .empty-text {
                font-size: 16px;
                line-height: 20px;
                color: var(--networkle-note-text-muted);
                font-style: italic;
            }

            /* ================== inline graph (view) ================== */
            .note-graph-preview-host {
                flex: 1 1 auto;
                min-height: min(280px, 40vh);
                height: auto;
                max-height: none;
                display: flex;
                flex-direction: column;
                min-width: 0;
                border-radius: var(--radius-lg);
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-subtle);
                overflow: hidden;
                box-sizing: border-box;
            }
            .note-graph-preview-host networkle-mini-graph {
                flex: 1 1 0%;
                min-height: 0;
                width: 100%;
            }

            /* ================== sidebar cards ================== */
            .card {
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                padding: var(--space-5);
                border-radius: var(--radius-lg);
            }
            .card-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
            }
            .card-title {
                margin: 0;
                font-size: 20px;
                line-height: 26px;
                font-weight: 700;
                color: var(--text-primary);
                font-family: var(--font-sans);
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
            }

            /* Карточка AI-сводки */
            .summary-card {
                background: var(--networkle-note-summary-bg);
            }
            .summary-card .card-title {
                color: var(--text-primary);
            }
            .summary-title-icon {
                width: 20px;
                height: 20px;
                flex-shrink: 0;
                background: var(--networkle-note-icon-gradient);
                -webkit-mask: var(--networkle-note-summary-spark-mask) center / contain no-repeat;
                mask: var(--networkle-note-summary-spark-mask) center / contain no-repeat;
            }
            .summary-card .summary-refresh-icon {
                width: 16px;
                height: 16px;
                display: block;
                background: var(--networkle-note-icon-gradient);
                -webkit-mask: var(--networkle-note-summary-refresh-mask) center / contain no-repeat;
                mask: var(--networkle-note-summary-refresh-mask) center / contain no-repeat;
            }
            .summary-meta {
                margin: 0;
                font-size: 12px;
                line-height: 15px;
                color: var(--networkle-note-text-muted);
            }
            .summary-text {
                margin: 0;
                font-size: 16px;
                line-height: 20px;
                color: var(--text-primary);
                white-space: pre-wrap;
            }
            .summary-analysis-error {
                margin: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .summary-analysis-error-title {
                margin: 0;
                font-size: 14px;
                line-height: 18px;
                font-weight: 700;
                color: var(--error);
            }
            .summary-analysis-error-detail {
                margin: 0;
                font-size: 13px;
                line-height: 18px;
                font-weight: 500;
                color: var(--error);
                opacity: 0.92;
                white-space: pre-wrap;
                word-break: break-word;
            }
            .summary-analysis-error-hint {
                margin: 0;
                font-size: 12px;
                line-height: 16px;
                color: var(--networkle-note-text-muted);
            }
            .summary-status {
                margin: 0;
                font-size: 14px;
                line-height: 18px;
                color: var(--text-secondary);
            }
            .summary-status.analyzing {
                animation: summaryPulse 1.25s ease-in-out infinite;
            }
            .summary-refresh-icon.spinning {
                animation: summarySpin 1s linear infinite;
            }
            .summary-progress {
                margin: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }
            .summary-progress-head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
            }
            .summary-progress-stage {
                color: var(--text-secondary);
                font-size: var(--text-xs);
            }
            .summary-progress-pct {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
            }
            .summary-tags {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-3);
            }
            .summary-tag {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 4px 12px;
                font-size: 12px;
                line-height: 15px;
                color: var(--text-primary);
                border-radius: var(--radius-full);
            }
            .summary-tag.tag-violet { background: var(--networkle-accent-violet); }
            .summary-tag.tag-yellow { background: var(--networkle-accent-yellow); }
            .summary-tag.tag-orange { background: var(--networkle-accent-orange); color: var(--text-primary); }
            .summary-tag.summary-tag--clickable {
                cursor: pointer;
                border: none;
                font: inherit;
                box-sizing: border-box;
            }
            .summary-tag.summary-tag--clickable:hover {
                filter: brightness(1.12);
            }

            /* Карточка задач */
            .tasks-card {
                background: var(--networkle-note-tasks-bg);
            }
            .tasks-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .task-row {
                display: flex;
                align-items: center;
                gap: var(--space-1);
            }
            .task-text {
                flex: 1;
                min-block-size: 48px;
                min-width: 0;
                font: inherit;
                color: var(--text-primary);
                overflow-wrap: anywhere;
                text-align: start;
                background: transparent;
                border: none;
                padding: 0;
                cursor: pointer;
            }
            .task-text:hover { text-decoration: underline; }
            .task-add-input {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding-inline-start: var(--space-4);
                background: var(--networkle-note-input-bg);
                border-radius: var(--radius-full);
                min-height: 48px;
            }
            .task-add-input:focus-within { outline: 2px solid var(--accent); }
            .task-retry { font-size: var(--text-sm); color: var(--text-secondary); }
            .task-add-input input {
                flex: 1;
                min-width: 0;
                background: transparent;
                border: none;
                outline: none;
                color: var(--text-primary);
                font-size: 16px;
                line-height: 20px;
                font-family: inherit;
            }
            .task-add-input input::placeholder { color: var(--networkle-note-text-muted); }

            @media (max-width: 767px) {
                .sidebar > .summary-card,
                .sidebar > .neighbors-section {
                    display: none;
                }
                .header {
                    flex-direction: column;
                    align-items: stretch;
                    gap: var(--space-3);
                }
                .title-block, .edit-mode .title-block { flex: none; }
                .edit-date { display: none; }
                .header-actions {
                    width: 100%;
                    gap: var(--space-2);
                    overflow: visible;
                    padding-bottom: 2px;
                }
                .mobile-header-panels {
                    display: block;
                    position: fixed;
                    top: calc(env(safe-area-inset-top, 0px) + 72px);
                    right: var(--space-3);
                    width: min(340px, calc(100vw - 24px));
                    z-index: 70;
                    max-height: min(320px, calc(100vh - 140px));
                    overflow: auto;
                    border: 1px solid var(--networkle-stroke);
                    border-radius: var(--radius-lg);
                    background: var(--networkle-surface-elevated);
                    box-shadow: var(--glass-shadow-medium);
                    padding: var(--space-2);
                }
                .mobile-header-panels::before {
                    content: '';
                    position: fixed;
                    top: calc(env(safe-area-inset-top, 0px) + 64px);
                    right: 58px;
                    width: 14px;
                    height: 14px;
                    border-left: 1px solid var(--networkle-stroke);
                    border-top: 1px solid var(--networkle-stroke);
                    background: var(--networkle-surface-elevated);
                    transform: rotate(45deg);
                }
                .mobile-header-panels > .card,
                .mobile-header-panels > .neighbors-section {
                    position: relative;
                    z-index: 1;
                    max-height: none;
                    box-shadow: none;
                }
                .mobile-header-panels > .neighbors-section {
                    padding: var(--space-3);
                    border-radius: var(--radius-md);
                    background: var(--networkle-surface-elevated);
                }
                .header-actions .pill-btn {
                    margin-inline-start: auto;
                    padding-inline: var(--space-4);
                }
                .card {
                    padding: var(--space-4);
                }
                .card-header {
                    align-items: flex-start;
                }
                .summary-tags {
                    gap: var(--space-2);
                }
                .summary-tag {
                    max-width: 100%;
                    white-space: normal;
                    text-align: left;
                }
            }

            .panel-empty {
                font-size: 14px;
                line-height: 18px;
                color: var(--networkle-note-text-muted);
            }

            /* ================== EDIT inputs ================== */
            .note-properties {
                min-width: 0;
                overflow-y: auto;
                align-self: start;
                max-height: 100%;
                box-sizing: border-box;
                padding: var(--space-4) var(--space-5);
                background: var(--glass-tint-subtle);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-lg);
            }
            .note-properties summary {
                min-height: 48px;
                font-weight: var(--font-semibold);
            }
            .note-properties summary platform-icon { color: var(--accent); }
            .note-properties[open] summary { margin-bottom: var(--space-3); }
            .note-semantics-edit, .edit-row {
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                gap: var(--space-4);
            }
            .note-semantics-edit { margin-top: var(--space-4); }
            .note-properties platform-field { min-width: 0; }
            .editor-footer {
                color: var(--text-secondary);
                font-size: var(--text-sm);
                display: flex;
                justify-content: space-between;
                gap: var(--space-2);
                flex-wrap: wrap;
                line-height: 1.5;
            }
            @container note (max-width: 960px) {
                .note-properties {
                    max-height: none;
                    overflow: visible;
                    padding: var(--space-2) var(--space-4);
                }
                .edit-mode .description-edit-wrap { height: clamp(240px, 46dvh, 480px); }
                .editor-footer kbd { display: none; }
            }
            .semantics-hint {
                margin: 0;
                font-size: 11px;
                line-height: 14px;
                color: var(--networkle-note-text-muted);
                font-weight: 400;
            }
            .semantics-clear {
                width: 28px;
                height: 28px;
                border: none;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--networkle-note-text-muted);
                display: inline-flex;
                align-items: center;
                justify-content: center;
                cursor: pointer;
            }
            .semantics-clear:hover {
                background: var(--networkle-note-action-bg);
                color: var(--text-primary);
            }
            .view-meta-ribbon {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-2);
            }
            .scope-pill {
                gap: 4px;
                display: inline-flex;
                align-items: center;
            }
            .scope-pill-user {
                border-color: var(--warning, orange);
            }
            .scope-pill-session {
                border-color: var(--info, blue);
            }
            .meta-pill {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 4px 10px;
                border-radius: var(--radius-full);
                border: 1px solid var(--networkle-stroke);
                background: var(--networkle-note-action-bg);
                color: var(--text-primary);
                font-size: 13px;
                line-height: 18px;
                font-weight: 500;
                cursor: pointer;
                font-family: inherit;
            }
            .meta-pill:hover {
                background: var(--networkle-note-action-bg-hover);
            }
            .meta-pill.kind-pill {
                cursor: default;
                background: var(--glass-tint-medium);
            }
            .meta-pill.context-pill {
                border-color: var(--glass-border-medium);
            }
            .description-edit-wrap {
                position: relative;
                display: flex;
                flex: 1 1 auto;
                flex-direction: column;
                min-height: 280px;
                min-width: 0;
            }
            .description-md-editor { width: 100%; }
            .form-error {
                padding: 10px 16px;
                background: var(--networkle-danger-bg);
                color: var(--error);
                border-radius: var(--radius-md);
                font-size: 14px;
            }

            /* Списки выбора сущности/упоминания живут в platform-popover
               (top layer, outside/Escape-dismiss); здесь только контент. */
            .mention-empty {
                padding: 8px 12px;
                color: var(--networkle-note-text-muted);
                font-size: 13px;
            }

            .mention-popover--entity-list {
                display: flex;
                flex-direction: column;
                min-width: 240px;
                max-height: 280px;
                overflow-y: auto;
            }

            .mention-row {
                display: flex;
                flex-direction: row;
                align-items: center;
                gap: var(--space-3);
                width: 100%;
                margin: 0;
                padding: var(--space-2) var(--space-3);
                box-sizing: border-box;
                border: none;
                border-bottom: 1px solid var(--networkle-stroke);
                border-radius: 0;
                background: transparent;
                color: var(--text-primary);
                font-family: inherit;
                font-size: 14px;
                line-height: 1.3;
                text-align: left;
                cursor: pointer;
                -webkit-appearance: none;
                appearance: none;
            }

            .mention-row:last-child {
                border-bottom: none;
            }

            .mention-row[aria-selected="true"],
            .mention-row:hover,
            .mention-row:focus-visible {
                background: var(--networkle-note-action-bg);
                outline: none;
            }

            .mention-row-lead {
                flex-shrink: 0;
                width: 36px;
                height: 36px;
                border-radius: var(--radius-md);
                display: inline-flex;
                align-items: center;
                justify-content: center;
                background: var(--glass-solid-medium);
                color: var(--accent);
            }

            .mention-row-body {
                flex: 1;
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 2px;
                align-items: flex-start;
            }

            .mention-row .mention-name {
                font-weight: 500;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                width: 100%;
                max-width: 100%;
            }

            .mention-row .mention-type {
                font-size: 12px;
                line-height: 1.2;
                color: var(--networkle-note-text-muted);
            }

            @keyframes summarySpin {
                from { transform: rotate(0deg); }
                to { transform: rotate(360deg); }
            }

            @keyframes summaryPulse {
                0%, 100% { opacity: 0.55; }
                50% { opacity: 1; }
            }
        `,
    ];

    private _entities: ResourceController;
    private _relationships: ResourceController;
    private _entityTypes: ResourceController;
    private _namespacesRes: ResourceController;
    private _updateOp: OpController;
    private _fileUpload: OpController;
    private _attachmentUpload: OpController;
    private _attachmentDelete: OpController;
    private _entitySearch: OpController;
    private _graphView: ControllerFor<'networkle/graph_view'>;
    private _noteCompose: ControllerFor<'networkle/note_compose'>;
    private _networkleSidebarDefaultNsSel: SelectController<string>;
    private _localeSel: SelectController<string>;
    private _writingScope: SelectController<string>;
    private _lastMobileToolbarPortHost: HTMLElement | null;
    private readonly _mobile = window.matchMedia('(max-width: 767px)');
    private _editAttachmentsMeta: Record<string, unknown>;
    private _mentionedEntityIds: Set<string>;
    private _mentionIndex = 0;
    private _mentionTriggerIndex: number;
    private _mentionToIndex: number;
    private _mentionDebounce: ReturnType<typeof setTimeout> | null;
    private _mentionRequestId: string | null;
    private _entitySearchPurpose: string;
    private _voiceSearchRequestId: string | null;
    private _contextSearchRequestId: string | null;
    private _mentionPreviewCloseTimer: ReturnType<typeof setTimeout> | null;
    private _mentionPreviewPinned: boolean;
    private _attachmentsPopoverCloseTimer: ReturnType<typeof setTimeout> | null;
    private _attachmentInputId: string;
    private _voiceSearchDeb: ReturnType<typeof setTimeout> | null;
    private _contextSearchDeb: ReturnType<typeof setTimeout> | null;
    private _writing: NoteWritingSession | undefined;
    private _draftId: string | undefined;
    private _draftTimer?: ReturnType<typeof setTimeout>;
    private _draftStatus: 'restored' | 'saved' | 'failed' | '' = '';
    private _draftFinished = false;
    private _uploadTargetMode: string;

    constructor() {
        super();
        this.note = null;
        this.card = null;
        this.relationshipTypes = [];
        this.mode = 'view';
        this.defaultNamespace = '';
        this.mobileHeaderPanel = '';
        this.aiAnalyzing = false;
        this.aiStatusText = '';
        this.aiProgressPct = 0;
        this.aiProgressStage = '';
        this.aiProgressStatus = '';
        this.markdownFormatting = false;
        this.markdownFormatProgress = null;
        this.mobileHeaderActionsHost = null;
        this._lastMobileToolbarPortHost = null;

        this._editName = '';
        this._editDescription = '';
        this._editDate = '';
        this._editTags = [];
        this._editAttachmentIds = [];
        this._editAttachmentsMeta = {};
        this._formError = '';

        this._mentionOpen = false;
        this._mentionQuery = '';
        this._mentionResults = [];
        this._mentionLoading = false;
        this._mentionAnchorRect = null;
        this._mentionHoverEntityId = '';
        this._mentionHoverAnchorRect = null;
        this._mentionPreviewOpen = false;
        this._mentionedEntityIds = new Set();
        this._mentionTriggerIndex = -1;
        this._mentionToIndex = -1;
        this._mentionDebounce = null;
        this._mentionRequestId = null;
        this._entitySearchPurpose = 'mention';

        this._voiceSearchRequestId = null;
        this._contextSearchRequestId = null;
        this._mentionPreviewCloseTimer = null;
        this._mentionPreviewPinned = false;
        this._attachmentsPopoverOpen = false;
        this._attachmentsPopoverMode = '';
        this._attachmentsPopoverCloseTimer = null;
        NOTE_ATTACHMENT_INPUT_SEQ += 1;
        this._attachmentInputId = `networkle-note-attachment-input-${NOTE_ATTACHMENT_INPUT_SEQ}`;

        this._editSubtype = '';
        this._editVoiceEntityId = '';
        this._editContextEntityId = '';
        this._voiceSearchQuery = '';
        this._voiceSearchOpen = false;
        this._voiceSearchResults = [];
        this._voiceSearchLoading = false;
        this._voiceSearchFilteredNoMatch = false;
        this._contextSearchQuery = '';
        this._contextSearchOpen = false;
        this._contextSearchResults = [];
        this._contextSearchLoading = false;
        this._contextSearchFilteredNoMatch = false;
        this._voiceSearchDeb = null;
        this._contextSearchDeb = null;

        this._entities = this.useResource(ENTITIES_NAME);
        this._relationships = this.useResource('networkle/relationships', { autoload: false });
        this._taskText = '';
        this._unlinkedTask = null;
        this._entityTypes = this.useResource(ENTITY_TYPES_NAME, { autoload: false });
        this._namespacesRes = this.useResource(NAMESPACES_NAME, { autoload: true });
        this._updateOp = this.useOp(ENTITY_UPDATE_OP);
        this.protectPendingChanges(() => Boolean(this._writing?.dirty || this._writing?.busy
            || (this._draftStatus === 'failed' && this._hasDraft())));
        this._fileUpload = this.useOp(FILE_UPLOAD_OP);
        this._attachmentUpload = this.useOp(ATTACHMENT_UPLOAD_OP);
        this._attachmentDelete = this.useOp(ATTACHMENT_DELETE_OP);
        this._entitySearch = this.useOp(ENTITY_SEARCH_OP);
        this._graphView = this.useSlice('networkle/graph_view');
        this._noteCompose = this.useSlice('networkle/note_compose');
        this._uploadTargetMode = 'edit';

        this._networkleSidebarDefaultNsSel = this.select(selectNetworkleSidebarOrDefaultNamespace);
        this._writingScope = this.select(noteAuthor);
        this._localeSel = this.select((state) => {
            const loc = state.i18n.locale.trim();
            if (loc.length === 0) {
                throw new Error('NetworkleNoteCardView: locale required');
            }
            return loc;
        });
    }

    override connectedCallback(): void {
        super.connectedCallback();

        this._hydrateEditFromNote();
        this._syncWriting();

        this.useDomEvent(window, 'pagehide', () => this._flushDraft());
        this.useDomEvent(document, 'visibilitychange', () => {
            if (document.hidden) this._flushDraft();
        });

        this.useEvent(this._fileUpload.op.events.SUCCEEDED, (event) => {
            const payload = event.payload;
            if (!isPlainRecord(payload) || !isPlainRecord(payload.result)) return;
            const result = payload.result;
            if (typeof result.file_id !== 'string') return;
            const uploadedSize = typeof result.file_size === 'number'
                ? result.file_size
                : (typeof result.size_bytes === 'number' ? result.size_bytes : 0);
            const uploadedUrl = typeof result.url === 'string' && result.url.length > 0
                ? result.url
                : (typeof result.download_url === 'string' ? result.download_url : '');
            const fileId = result.file_id;
            const uploadedName = typeof result.original_name === 'string' && result.original_name.length > 0
                ? result.original_name
                : fileId;
            this._editAttachmentIds = [...this._editAttachmentIds, fileId];
            this._editAttachmentsMeta = {
                ...this._editAttachmentsMeta,
                [fileId]: {
                    name: uploadedName,
                    size: uploadedSize,
                    content_type: result.content_type,
                    download_url: uploadedUrl,
                },
            };
        });

        this.useEvent(this._attachmentUpload.op.events.SUCCEEDED, (event) => {
            if (this.mode !== 'view') {
                return;
            }
            const payload = event.payload;
            if (!isPlainRecord(payload) || !isPlainRecord(payload.result)) {
                return;
            }
            const result = payload.result;
            if (result.markdown_format_queued !== true) {
                return;
            }
            this.emit('markdown-format-attachment-queued');
        });

        this.useEvent(this._entitySearch.op.events.SUCCEEDED, (event) => {
            const meta = event && event.meta;
            const cid = meta && typeof meta.causation_id === 'string' ? meta.causation_id : null;
            const purpose = this._entitySearchPurpose;
            const payload = event.payload;
            const result = isPlainRecord(payload) && isPlainRecord(payload.result) ? payload.result : null;
            const rawItems = result !== null && Array.isArray(result.items) ? result.items : [];

            if (purpose === 'mention') {
                if (this._mentionRequestId === null || cid !== this._mentionRequestId) return;
                this._mentionResults = rawItems.filter(
                    (it: Record<string, unknown>) => this.note === null || it.entity_id !== this.note.entity_id,
                );
                this._mentionLoading = false;
                return;
            }
            if (purpose === 'voice') {
                if (this._voiceSearchRequestId === null || cid !== this._voiceSearchRequestId) return;
                const allow = this._voiceTargetTypeIdSet();
                const filtered = rawItems.filter(
                    (it: Record<string, unknown>) => typeof it.entity_type === 'string' && allow.has(it.entity_type),
                );
                this._voiceSearchFilteredNoMatch = rawItems.length > 0 && filtered.length === 0;
                this._voiceSearchResults = filtered;
                this._voiceSearchLoading = false;
                return;
            }
            if (purpose === 'context') {
                if (this._contextSearchRequestId === null || cid !== this._contextSearchRequestId) return;
                const allow = this._contextAnchorTypeIdSet();
                const filtered = rawItems.filter(
                    (it: Record<string, unknown>) => typeof it.entity_type === 'string' && allow.has(it.entity_type),
                );
                this._contextSearchFilteredNoMatch = rawItems.length > 0 && filtered.length === 0;
                this._contextSearchResults = filtered;
                this._contextSearchLoading = false;
            }
        });
        this.useEvent(this._entitySearch.op.events.FAILED, (event) => {
            const meta = event && event.meta;
            const cid = meta && typeof meta.causation_id === 'string' ? meta.causation_id : null;
            const purpose = this._entitySearchPurpose;
            if (purpose === 'mention') {
                if (this._mentionRequestId === null || cid !== this._mentionRequestId) return;
                this._mentionResults = [];
                this._mentionLoading = false;
                return;
            }
            if (purpose === 'voice') {
                if (this._voiceSearchRequestId === null || cid !== this._voiceSearchRequestId) return;
                this._voiceSearchResults = [];
                this._voiceSearchFilteredNoMatch = false;
                this._voiceSearchLoading = false;
                return;
            }
            if (purpose === 'context') {
                if (this._contextSearchRequestId === null || cid !== this._contextSearchRequestId) return;
                this._contextSearchResults = [];
                this._contextSearchFilteredNoMatch = false;
                this._contextSearchLoading = false;
            }
        });

        this.useDomEvent(this._mobile, 'change', () => this.requestUpdate());
        this.useDomEvent<KeyboardEvent>(this.renderRoot, 'keydown', event => {
            if (this._writing && event.key === 'Escape' && !this._mentionOpen && !event.isComposing) {
                event.preventDefault();
                event.stopPropagation();
                void this._finishWriting();
                return;
            }
            if (this.mode === 'edit' || this._writing) this._onEditorKeydown(event);
        }, { capture: true });
    }

    override disconnectedCallback(): void {
        this._flushDraft();
        this._leaveWriting();
        if (this._mentionDebounce !== null) {
            clearTimeout(this._mentionDebounce);
            this._mentionDebounce = null;
        }
        if (this._voiceSearchDeb !== null) {
            clearTimeout(this._voiceSearchDeb);
            this._voiceSearchDeb = null;
        }
        if (this._contextSearchDeb !== null) {
            clearTimeout(this._contextSearchDeb);
            this._contextSearchDeb = null;
        }
        if (this._mentionPreviewCloseTimer !== null) {
            clearTimeout(this._mentionPreviewCloseTimer);
            this._mentionPreviewCloseTimer = null;
        }
        if (this._attachmentsPopoverCloseTimer !== null) {
            clearTimeout(this._attachmentsPopoverCloseTimer);
            this._attachmentsPopoverCloseTimer = null;
        }
        this._teardownMobileToolbarPortRendering();
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('note') && this.note?.entity_id !== changed.get('note')?.entity_id) {
            this._taskText = '';
            this._unlinkedTask = null;
        }
        if (changed.has('note') || changed.has('mode')) this._syncWriting();
        if (this.note === null && this._draftId !== this._composeDocumentId()) this._hydrateEditFromNote();
        if (
            changed.has('note')
            || changed.has('card')
            || changed.has('defaultNamespace')
            || changed.has('mode')
        ) {
            this._reloadNoteEntityTypesList();
            if (this.mode === 'edit') {
                if (changed.has('mode') || (changed.has('note')
                    && changed.get('note')?.entity_id !== this.note?.entity_id)) {
                    this._hydrateEditFromNote();
                } else if (changed.has('card') && !changed.get('card')) {
                    this._hydrateGraphEditorsFromCard();
                }
            }
        }
        if (this.note === null && this.mode !== 'edit') {
            this.mode = 'edit';
        }
    }

    _reloadNoteEntityTypesList() {
        const ns = this._effectiveNamespace();
        if (typeof ns !== 'string' || ns.length === 0) {
            return;
        }
        this._entityTypes.load({ namespace: ns, limit: 200, offset: 0 });
    }

    _effectiveNamespace() {
        if (this.note !== null && typeof this.note.namespace === 'string' && this.note.namespace.length > 0) {
            return this.note.namespace;
        }
        if (typeof this.defaultNamespace === 'string' && this.defaultNamespace.trim().length > 0) {
            return this.defaultNamespace.trim();
        }
        const sel = this._networkleSidebarDefaultNsSel;
        if (sel && typeof sel.value === 'string' && sel.value.length > 0) {
            return sel.value;
        }
        return 'default';
    }

    _namespaceRecord() {
        const ns = this._effectiveNamespace();
        if (typeof ns !== 'string' || ns.length === 0) {
            return undefined;
        }
        const res = this._namespacesRes;
        if (res === undefined || res === null || typeof res.byId !== 'object' || res.byId === null) {
            return undefined;
        }
        return res.byId[ns];
    }

    _namespaceNetworkleSettings(): Record<string, unknown> | null {
        const row = this._namespaceRecord();
        if (row === undefined || row === null) {
            return null;
        }
        const cs = row.networkle_settings;
        if (!isPlainRecord(cs)) {
            return null;
        }
        return cs;
    }

    _showNoteVoiceAuthorUi() {
        const cs = this._namespaceNetworkleSettings();
        if (cs !== null && cs.show_note_voice_ui === false) {
            return false;
        }
        return true;
    }

    _entityTypeItems() {
        const ctrl = this._entityTypes;
        if (
            ctrl === undefined
            || ctrl === null
            || ctrl.items === undefined
            || !Array.isArray(ctrl.items)
        ) {
            return [];
        }
        return ctrl.items;
    }

    _voiceTargetTypeIdSet() {
        const ids = new Set();
        const items = this._entityTypeItems();
        for (const row of items) {
            if (typeof row !== 'object' || row === null) continue;
            if (typeof row.type_id !== 'string' || row.type_id.length === 0) continue;
            if (row.is_voice_target === true) {
                ids.add(row.type_id);
            }
        }
        return ids;
    }

    _contextAnchorTypeIdSet() {
        const ids = new Set();
        const items = this._entityTypeItems();
        for (const row of items) {
            if (typeof row !== 'object' || row === null) continue;
            if (typeof row.type_id !== 'string' || row.type_id.length === 0) continue;
            if (row.is_context_anchor === true) {
                ids.add(row.type_id);
            }
        }
        return ids;
    }

    _contextAnchorSearchPlaceholder() {
        const ids = [...this._contextAnchorTypeIdSet()];
        if (ids.length === 0) {
            return this.t('note_edit.context_anchor_search');
        }
        const parts = ids
            .map((typeId) => this._subtypeNameByTypeId(typeId))
            .filter((label) => label.length > 0);
        if (parts.length === 0) {
            return this.t('note_edit.context_anchor_search');
        }
        const typesLabel = parts.slice(0, 16).join(', ');
        return this.t('note_edit.context_anchor_search_types', { types: typesLabel });
    }

    _noteFamilySubtypeSelectableIdsSorted() {
        const types = this._entityTypeItems();
        if (types.length === 0) {
            return [];
        }
        const noteRow = types.find(
            (row) => typeof row === 'object' && row !== null && row.type_id === NOTE_ROOT_ENTITY_TYPE_ID,
        );
        if (noteRow === undefined) {
            return [];
        }
        const childrenByParent = new Map();
        for (const row of types) {
            if (typeof row !== 'object' || row === null) continue;
            if (typeof row.type_id !== 'string' || row.type_id.length === 0) continue;
            const p =
                typeof row.parent_type_id === 'string' && row.parent_type_id.length > 0
                    ? row.parent_type_id
                    : '';
            const list = childrenByParent.has(p) ? childrenByParent.get(p) : [];
            list.push(row.type_id);
            childrenByParent.set(p, list);
        }
        const out = [];
        const queue = [NOTE_ROOT_ENTITY_TYPE_ID];
        while (queue.length > 0) {
            const cur = queue.shift();
            const rawKids = childrenByParent.get(cur);
            const kids =
                rawKids !== undefined && Array.isArray(rawKids) ? rawKids : [];
            for (const k of kids) {
                if (k !== NOTE_ROOT_ENTITY_TYPE_ID) {
                    out.push(k);
                }
                queue.push(k);
            }
        }
        const nameById = new Map();
        for (const row of types) {
            if (typeof row !== 'object' || row === null) continue;
            if (typeof row.type_id !== 'string') continue;
            const label = typeof row.name === 'string' && row.name.length > 0 ? row.name : row.type_id;
            nameById.set(row.type_id, label.toLowerCase());
        }
        out.sort((a, b) => {
            const la = nameById.has(a) ? nameById.get(a) : a;
            const lb = nameById.has(b) ? nameById.get(b) : b;
            if (la < lb) return -1;
            if (la > lb) return 1;
            return a.localeCompare(b);
        });
        return out;
    }

    _subtypeNameByTypeId(typeId: unknown): string {
        if (typeof typeId !== 'string' || typeId.length === 0) {
            return '';
        }
        const items = this._entityTypeItems();
        for (const row of items) {
            if (typeof row !== 'object' || row === null) continue;
            if (row.type_id === typeId) {
                if (typeof row.name === 'string' && row.name.length > 0) {
                    return row.name;
                }
                return typeId;
            }
        }
        return typeId;
    }

    _pickerIconNameForItem(item: { entity_type?: unknown; entity_subtype?: unknown; namespace?: unknown } | null): string {
        if (item === null) {
            return fallbackEntityGlyph();
        }
        const record: Record<string, unknown> = {
            entity_type: item.entity_type,
            entity_subtype: item.entity_subtype,
            namespace: item.namespace,
        };
        return entityDisplayIconName(record, this._entityTypeItems());
    }

    _pickerTypeLabelForItem(item: Record<string, unknown>): string {
        if (!item || typeof item !== 'object') {
            return '';
        }
        const root = typeof item.entity_type === 'string' ? item.entity_type.trim() : '';
        const sub = typeof item.entity_subtype === 'string' ? item.entity_subtype.trim() : '';
        if (sub.length > 0) {
            return `${this._subtypeNameByTypeId(root)} / ${this._subtypeNameByTypeId(sub)}`;
        }
        return this._subtypeNameByTypeId(root);
    }

    _hydrateGraphEditorsFromCard() {
        if (this.note === null) {
            this._editVoiceEntityId = '';
            this._editContextEntityId = '';
            return;
        }
        const relationships = Array.isArray(this.card?.relationships) ? this.card.relationships : [];
        const noteId = this.note ? this.note.entity_id : '';
        const v = relationships.find(
            (r) => r.relationship_type === 'note_voice' && r.source_entity_id === noteId,
        );
        this._editVoiceEntityId =
            typeof v?.target_entity_id === 'string' && v.target_entity_id.length > 0
                ? v.target_entity_id
                : '';
        const c = relationships.find(
            (r) => r.relationship_type === 'in_context' && r.source_entity_id === noteId,
        );
        this._editContextEntityId =
            typeof c?.target_entity_id === 'string' && c.target_entity_id.length > 0
                ? c.target_entity_id
                : '';

        const cardRelated = this.card !== null && Array.isArray(this.card.related_entities)
            ? this.card.related_entities
            : [];
        let voiceLabel = '';
        if (this._editVoiceEntityId.length > 0) {
            const row = cardRelated.find((x) => x.entity_id === this._editVoiceEntityId);
            voiceLabel =
                row !== null && row !== undefined && typeof row.name === 'string' && row.name.length > 0
                    ? row.name
                    : this._editVoiceEntityId;
        }
        let ctxLabel = '';
        if (this._editContextEntityId.length > 0) {
            const rowCtx = cardRelated.find((x) => x.entity_id === this._editContextEntityId);
            ctxLabel =
                rowCtx !== null
                && rowCtx !== undefined
                && typeof rowCtx.name === 'string'
                && rowCtx.name.length > 0
                    ? rowCtx.name
                    : this._editContextEntityId;
        }
        if (voiceLabel.length > 0) {
            this._voiceSearchQuery = voiceLabel;
        }
        if (ctxLabel.length > 0) {
            this._contextSearchQuery = ctxLabel;
        }
    }
    _takeComposeDescription() {
        const slice = this._noteCompose.value;
        if (!slice || typeof slice.description !== 'string') {
            throw new Error('networkle-note-card-view: networkle/note_compose.description must be string');
        }
        const seed = slice.description;
        if (seed.length === 0) {
            return '';
        }
        this._noteCompose.setDescription({ description: '' });
        return seed;
    }

    private _composeDocumentId(): string {
        return draftId(this._writingScope.value, this.defaultNamespace);
    }

    private _hasDraft(): boolean {
        return Boolean(this._editName.trim() || this._editDescription.trim() || this._editTags.length
            || this._editAttachmentIds.length || this._editSubtype || this._editVoiceEntityId || this._editContextEntityId);
    }

    private _flushDraft(): void {
        clearTimeout(this._draftTimer);
        if (!this._draftId || this._draftFinished) return;
        const data = this._hasDraft() ? {
            title: this._editName, text: this._editDescription, date: this._editDate,
            tags: this._editTags, files: this._editAttachmentIds, subtype: this._editSubtype,
            voice: this._editVoiceEntityId, context: this._editContextEntityId,
        } : null;
        this._draftStatus = !writeNoteDraft(this._draftId, data) ? 'failed' : data ? 'saved' : '';
        this.requestUpdate();
    }

    _hydrateEditFromNote() {
        const note = this.note;
        if (note === null) {
            const id = this._composeDocumentId();
            if (this._draftId === id) return;
            this._flushDraft();
            this._draftId = id;
            this._draftFinished = false;
            const saved = readNoteDraft(id);
            const draft = saved === 'unavailable' ? null : saved;
            this._draftStatus = saved === 'unavailable' ? 'failed' : draft ? 'restored' : '';
            const seed = this._takeComposeDescription();
            this._editName = draft ? draft.title : '';
            this._editDescription = draft ? [draft.text, seed].filter(Boolean).join('\n\n') : seed;
            this._editDate = draft ? draft.date : calendarToday().toString();
            this._editTags = draft ? draft.tags : [];
            this._editAttachmentIds = draft ? draft.files : [];
            this._editAttachmentsMeta = {};
            this._mentionedEntityIds = this._extractMentionedIds(this._editDescription);
            this._formError = '';
            this._editSubtype = draft ? draft.subtype : '';
            this._editVoiceEntityId = draft ? draft.voice : '';
            this._editContextEntityId = draft ? draft.context : '';
            this._voiceSearchQuery = '';
            this._contextSearchQuery = '';
            this._voiceSearchOpen = false;
            this._contextSearchOpen = false;
            this._voiceSearchResults = [];
            this._voiceSearchLoading = false;
            this._voiceSearchFilteredNoMatch = false;
            this._contextSearchResults = [];
            this._contextSearchLoading = false;
            this._contextSearchFilteredNoMatch = false;
            return;
        }
        this._flushDraft();
        this._draftId = undefined;
        this._draftStatus = '';
        this._editName = typeof note.name === 'string' ? note.name : '';
        this._editDescription = typeof note.description === 'string' ? note.description : '';
        const dateAttr = isPlainRecord(note.attributes) ? note.attributes.note_date : null;
        const sourceDate = typeof note.note_date === 'string' && note.note_date.length > 0
            ? note.note_date
            : (typeof dateAttr === 'string' ? dateAttr : '');
        this._editDate = normalizeIsoDateForField(sourceDate);
        this._editTags = Array.isArray(note.tags) ? [...note.tags] : [];
        this._editAttachmentIds = Array.isArray(note.attachment_ids) ? [...note.attachment_ids] : [];
        this._editAttachmentsMeta = {};
        this._mentionedEntityIds = this._extractMentionedIds(this._editDescription);
        this._formError = '';
        const subRaw = typeof note.entity_subtype === 'string' ? note.entity_subtype.trim() : '';
        this._editSubtype = subRaw.length > 0 ? subRaw : '';
        this._hydrateGraphEditorsFromCard();
    }

    _activeLocale() {
        const raw = this._localeSel.value;
        return typeof raw === 'string' && raw.length > 0 ? raw : 'en';
    }

    _formatNoteDate(value: unknown): string {
        if (typeof value !== 'string' || value.length === 0) {
            return '';
        }
        return formatPlatformDate(value, this._activeLocale(), NOTE_DATE_OPTIONS);
    }

    _formatSummaryTime(value: unknown): string {
        if (typeof value !== 'string' || value.length === 0) {
            return '';
        }
        return formatPlatformTime(value, this._activeLocale());
    }

    _summaryText() {
        const attrs = this.note?.attributes;
        if (!isPlainRecord(attrs)) {
            return '';
        }
        const text = attrs.ai_summary;
        if (typeof text !== 'string') {
            return '';
        }
        return text.trim();
    }

    _summaryGeneratedAt() {
        const attrs = this.note?.attributes;
        if (!isPlainRecord(attrs)) {
            return '';
        }
        const value = attrs.ai_summary_generated_at;
        if (typeof value !== 'string') {
            return '';
        }
        return this._formatSummaryTime(value);
    }

    _summaryEntities() {
        const attrs = this.note?.attributes;
        if (!isPlainRecord(attrs)) {
            return [];
        }
        const items = attrs.ai_summary_entities;
        if (!Array.isArray(items)) {
            return [];
        }
        return items
            .filter((item) => typeof item === 'string' && item.trim().length > 0)
            .slice(0, 8);
    }

    _noteAnalysisErrorMessage() {
        const note = this.note;
        if (!isPlainRecord(note)) {
            return '';
        }
        const attrs = note.attributes;
        if (!isPlainRecord(attrs)) {
            return '';
        }
        const msg = attrs.ai_analysis_last_error;
        if (typeof msg !== 'string') {
            return '';
        }
        return msg.trim();
    }

    _voiceContextChips() {
        const relationships: Record<string, unknown>[] = Array.isArray(this.card?.relationships)
            ? this.card.relationships
            : [];
        const noteId = this.note ? this.note.entity_id : '';
        const cardRelated = this.card !== null && Array.isArray(this.card.related_entities)
            ? this.card.related_entities
            : [];
        const findOutgoingTarget = (typeId: string) => {
            const rel = relationships.find(
                (r) => r.relationship_type === typeId && r.source_entity_id === noteId,
            );
            if (!rel || typeof rel.target_entity_id !== 'string' || rel.target_entity_id.length === 0) {
                return null;
            }
            const targetId = rel.target_entity_id;
            const related = cardRelated.find((e) => e.entity_id === targetId);
            const label =
                related !== undefined
                && typeof related.name === 'string'
                && related.name.length > 0
                    ? related.name
                    : targetId;
            const entity_type =
                related !== undefined && typeof related.entity_type === 'string'
                    ? related.entity_type
                    : '';
            const entity_subtype =
                related !== undefined && typeof related.entity_subtype === 'string'
                    ? related.entity_subtype
                    : '';
            return { entity_id: targetId, label, entity_type, entity_subtype };
        };
        return {
            voice: findOutgoingTarget('note_voice'),
            context: findOutgoingTarget('in_context'),
        };
    }

    _relationshipTypeLabel(typeId: unknown): string {
        if (!Array.isArray(this.relationshipTypes)) {
            return String(typeId);
        }
        const found = this.relationshipTypes.find((rt: Record<string, unknown>) => rt && rt.type_id === typeId);
        if (!found) return String(typeId);
        return typeof found.name === 'string' && found.name.length > 0 ? found.name : String(typeId);
    }

    _entityLabelById(entityId: unknown): string {
        if (typeof entityId !== 'string' || entityId.length === 0) {
            return '';
        }
        const cardRelated = this.card !== null && Array.isArray(this.card.related_entities)
            ? this.card.related_entities
            : [];
        const related = cardRelated.find((e) => e.entity_id === entityId);
        if (!related) return entityId;
        return typeof related.name === 'string' && related.name.length > 0 ? related.name : entityId;
    }

    _emitEntityOpen(entityId: unknown, entityType?: unknown): void {
        if (typeof entityId !== 'string' || entityId.length === 0) {
            return;
        }
        if (typeof entityType === 'string' && entityType.trim().length > 0) {
            this.emit('entity-open', { entityId, entity_type: entityType.trim() });
            return;
        }
        this.emit('entity-open', { entityId });
    }

    _openMentionPreview(chip: Element | null): void {
        if (!chip) return;
        const entityId = chip.getAttribute('data-entity-id');
        if (typeof entityId !== 'string' || entityId.length === 0) {
            return;
        }
        if (this._mentionPreviewCloseTimer !== null) {
            clearTimeout(this._mentionPreviewCloseTimer);
            this._mentionPreviewCloseTimer = null;
        }
        const rect = chip.getBoundingClientRect();
        this._mentionHoverEntityId = entityId;
        this._mentionHoverAnchorRect = {
            left: rect.left,
            top: rect.top,
            width: rect.width,
            height: rect.height,
        };
        this._mentionPreviewOpen = true;
    }

    _closeMentionPreviewNow() {
        if (this._mentionPreviewCloseTimer !== null) {
            clearTimeout(this._mentionPreviewCloseTimer);
            this._mentionPreviewCloseTimer = null;
        }
        this._mentionPreviewOpen = false;
        this._mentionHoverEntityId = '';
        this._mentionHoverAnchorRect = null;
        this._mentionPreviewPinned = false;
    }

    _scheduleMentionPreviewClose() {
        if (this._mentionPreviewPinned) {
            return;
        }
        if (this._mentionPreviewCloseTimer !== null) {
            clearTimeout(this._mentionPreviewCloseTimer);
        }
        this._mentionPreviewCloseTimer = setTimeout(() => {
            this._mentionPreviewCloseTimer = null;
            if (!this._mentionPreviewPinned) {
                this._closeMentionPreviewNow();
            }
        }, 120);
    }

    _closestMentionChipFromTarget(target: EventTarget | null): HTMLElement | null {
        if (target === null || target === undefined) {
            return null;
        }
        const el = target instanceof Element
            ? target
            : (target instanceof Node ? target.parentElement : null);
        if (el === null || typeof el.closest !== 'function') {
            return null;
        }
        return el.closest('.mention-chip');
    }

    _onMarkdownMouseMove(event: MouseEvent): void {
        const chip = this._closestMentionChipFromTarget(event.target);
        if (chip === null) {
            return;
        }
        this._openMentionPreview(chip);
    }

    _onMarkdownMouseLeave(event: MouseEvent): void {
        const relatedTarget = event ? event.relatedTarget : null;
        if (relatedTarget instanceof Node && this.renderRoot.contains(relatedTarget)) {
            const inPreview = relatedTarget instanceof Element && relatedTarget.closest('networkle-entity-hover-preview');
            if (inPreview) {
                return;
            }
        }
        this._scheduleMentionPreviewClose();
    }

    _onPreviewEnter() {
        this._mentionPreviewPinned = true;
        if (this._mentionPreviewCloseTimer !== null) {
            clearTimeout(this._mentionPreviewCloseTimer);
            this._mentionPreviewCloseTimer = null;
        }
    }

    _onPreviewLeave() {
        this._mentionPreviewPinned = false;
        this._scheduleMentionPreviewClose();
    }

    _onPreviewOpen(event: CustomEvent) {
        const entityId = event.detail && typeof event.detail.entityId === 'string'
            ? event.detail.entityId
            : this._mentionHoverEntityId;
        this._closeMentionPreviewNow();
        this._emitEntityOpen(entityId);
    }

    _onMarkdownClick(event: Event) {
        const target = event.target;
        const targetElement = target instanceof Element
            ? target
            : (target instanceof Node ? target.parentElement : null);
        if (targetElement === null) return;
        const entityLink = targetElement.closest('a[href^="entity:"]');
        if (entityLink !== null) {
            const href = entityLink.getAttribute('href');
            if (typeof href === 'string' && href.startsWith('entity:') && href.length > 'entity:'.length) {
                event.preventDefault();
                this._closeMentionPreviewNow();
                this._emitEntityOpen(href.slice('entity:'.length));
                return;
            }
        }
        const chip = targetElement.closest('.mention-chip');
        if (chip === null) {
            if (!targetElement.closest('a, button, input, summary')) void this._beginWriting(event, false);
            return;
        }
        const entityId = chip.getAttribute('data-entity-id');
        if (typeof entityId !== 'string' || entityId.length === 0) return;
        event.preventDefault();
        this._closeMentionPreviewNow();
        this._emitEntityOpen(entityId);
    }

    private _writingKey(): string {
        return JSON.stringify([this._writingScope.value, this.note?.namespace, this.note?.entity_id]);
    }

    private _syncWriting(): void {
        const key = this._writingKey();
        if (this._writing && (this._writing.key !== key || this.mode !== 'view')) this._leaveWriting();
        if (!this.note || this.mode !== 'view' || this._writing) return;
        const draft = NoteWritingSession.resume(this.bus, key);
        if (draft) this._attachWriting(draft);
    }

    private _attachWriting(draft: NoteWritingSession): void {
        this._writing = draft;
        draft.changed = () => this.requestUpdate();
        this._editName = draft.current.name;
        this._editDescription = draft.current.description;
        this._mentionedEntityIds = this._extractMentionedIds(this._editDescription);
        this.requestUpdate();
    }

    private _onWritingKey(event: KeyboardEvent, title: boolean): void {
        if (event.key !== 'Enter' || event.target !== event.currentTarget || event.isComposing) return;
        event.preventDefault();
        void this._beginWriting(event, title);
    }

    private async _beginWriting(event: Event, title: boolean): Promise<void> {
        if (this._writing || this.mode !== 'view' || this.markdownFormatting
            || this.mobileHeaderPanel === 'graph' || typeof this.note?.entity_id !== 'string') return;
        if (event instanceof MouseEvent && (event.defaultPrevented || event.ctrlKey || event.metaKey
            || event.shiftKey || event.altKey || window.getSelection()?.isCollapsed === false)) return;
        this._closeMentionPreviewNow();
        this._hydrateEditFromNote();
        const draft = new NoteWritingSession(this.bus, this._writingKey(),
            { name: this._editName, description: this._editDescription }, this.note.entity_id);
        const source = title ? this._editName : this._editDescription;
        const position = event instanceof MouseEvent && this.shadowRoot
            ? writingOffset(event, this.shadowRoot, source) : source.length;
        this._attachWriting(draft);
        await this.updateComplete;
        if (!this.isConnected || this._writing !== draft) return;
        if (title) {
            const field = this.renderRoot.querySelector<HTMLTextAreaElement>('.title-input');
            field?.focus();
            field?.setSelectionRange(position, position);
        } else {
            this.renderRoot.querySelector<PlatformMarkdownEditor>('.description-md-editor')?.focusAt(position);
        }
    }

    private _writer(draft: NoteWritingSession) {
        const hasAttachments = this._editAttachmentIds.length > 0;
        return async (patch: Partial<typeof draft.current>): Promise<string | null> => {
            if (!draft.current.name.trim() && !draft.current.description.trim() && !hasAttachments) {
                return this.t('note_edit.err_name_or_description_required');
            }
            const result = await this._updateOp.run({
                entity_id: draft.entityId, ...patch, suppressSuccessToast: true,
            });
            return result === null ? this._updateOp.error || this.t('note_edit.err_save') : null;
        };
    }

    private _queueWriting(): void {
        const draft = this._writing;
        if (draft) draft.edit({ name: this._editName, description: this._editDescription }, this._writer(draft));
    }

    private async _saveWriting(): Promise<void> {
        const draft = this._writing;
        if (draft) await draft.flush(this._writer(draft));
    }

    private _leaveWriting(): void {
        const draft = this._writing;
        if (!draft) return;
        draft.changed = undefined;
        if (!draft.error) void this._saveWriting();
        this._writing = undefined;
        this._closeMention();
    }

    private async _finishWriting(): Promise<void> {
        const draft = this._writing;
        if (!draft) return;
        await this._saveWriting();
        if (this._writing !== draft || draft.dirty || draft.error) return;
        this._leaveWriting();
        this.requestUpdate();
        await this.updateComplete;
        this.renderRoot.querySelector<HTMLElement>('.markdown, .empty-text')?.focus({ preventScroll: true });
    }

    _onNameInput(e: Event): void {
        const target = e.target;
        if (!(target instanceof HTMLTextAreaElement)) {
            throw new Error('note-card: title required');
        }
        // Pasted line breaks wrap visually but the graph stores a single-line name.
        this._editName = target.value.replace(/[\r\n]+/g, ' ');
        this._queueWriting();
    }
    _onDescriptionChange(e: CustomEvent) {
        const detail = e && e.detail;
        const value = detail && typeof detail.value === 'string' ? detail.value : '';
        // A fresh mention-query follows change only while the token is still active.
        if (this._mentionOpen) this._closeMention();
        this._editDescription = value;
        this._queueWriting();
        this._mentionedEntityIds = this._extractMentionedIds(this._editDescription);
    }
    _onDescriptionMentionQuery(e: CustomEvent) {
        const detail = e && e.detail;
        if (!detail || typeof detail.query !== 'string') {
            this._closeMention();
            return;
        }
        if (typeof detail.from !== 'number' || typeof detail.to !== 'number') {
            this._closeMention();
            return;
        }
        this._mentionTriggerIndex = detail.from;
        this._mentionQuery = detail.query;
        this._mentionToIndex = detail.to;
        const rect = detail.rect;
        this._mentionAnchorRect = rect && [rect.left, rect.top, rect.width, rect.height].every(Number.isFinite)
            ? rect : null;
        this._mentionIndex = 0;
        this._mentionRequestId = null;
        this._mentionOpen = true;
        if (this._mentionDebounce !== null) {
            clearTimeout(this._mentionDebounce);
        }
        if (this._mentionQuery.length === 0) {
            this._mentionResults = [];
            this._mentionLoading = false;
            return;
        }
        this._mentionLoading = true;
        this._mentionDebounce = setTimeout(() => {
            this._mentionDebounce = null;
            const namespace = this._currentNamespaceForSearch();
            const payload: Record<string, unknown> = { query: this._mentionQuery, limit: 10 };
            if (typeof namespace === 'string' && namespace.length > 0) {
                payload.namespace = namespace;
            }
            this._entitySearchPurpose = 'mention';
            this._mentionRequestId = this._dispatchEntitySearchRequested(payload);
        }, 200);
    }
    private _onMentionKeydown(event: KeyboardEvent): void {
        if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
        const count = this._mentionResults.length;
        if (['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Tab'].includes(event.key)) {
            this._closeMention();
            return;
        }
        if (event.key === 'Escape') {
            this._closeMention();
        } else if (this._mentionLoading || !count) {
            return;
        } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            this._mentionIndex = (this._mentionIndex + (event.key === 'ArrowDown' ? 1 : -1) + count) % count;
            this.requestUpdate();
            this.renderRoot.querySelectorAll('.mention-row')[this._mentionIndex]?.scrollIntoView({ block: 'nearest' });
        } else if (event.key === 'Enter') {
            const item = this._mentionResults[this._mentionIndex];
            if (item) this._onMentionPick(item);
        } else {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
    }

    _extractMentionedIds(text: string): Set<string> {
        const ids = new Set<string>();
        if (typeof text !== 'string' || text.length === 0) return ids;
        let match: RegExpExecArray | null;
        const re = new RegExp(MENTION_REGEX.source, 'g');
        while ((match = re.exec(text)) !== null) {
            const entityId = match[2];
            if (entityId === undefined) {
                throw new Error('note-card: mention id missing');
            }
            ids.add(entityId);
        }
        return ids;
    }

    _closeMention() {
        this._mentionRequestId = null;
        this._mentionOpen = false;
        this._mentionAnchorRect = null;
        this._mentionQuery = '';
        this._mentionResults = [];
        this._mentionLoading = false;
        this._mentionTriggerIndex = -1;
        this._mentionToIndex = -1;
        if (this._mentionDebounce !== null) {
            clearTimeout(this._mentionDebounce);
            this._mentionDebounce = null;
        }
    }

    _currentNamespaceForSearch() {
        if (this.note !== null && typeof this.note.namespace === 'string' && this.note.namespace.length > 0) {
            return this.note.namespace;
        }
        if (typeof this.defaultNamespace === 'string' && this.defaultNamespace.length > 0) {
            return this.defaultNamespace;
        }
        return null;
    }

    _dispatchEntitySearchRequested(payload: Record<string, unknown>): string {
        const ev = this.dispatch(this._entitySearch.op.events.REQUESTED, payload, { source: 'local' });
        if (ev === null || ev.id.length === 0) {
            throw new Error('NetworkleNoteCardView: entity search REQUESTED did not return event id');
        }
        return ev.id;
    }

    _entitySearchAnchor(kind: 'voice' | 'context' | 'mention'): HTMLElement | null {
        const selector = kind === 'mention'
            ? '.description-edit-wrap'
            : `.entity-search-wrap--${kind}`;
        const el = this.renderRoot?.querySelector?.(selector);
        return el instanceof HTMLElement ? el : null;
    }

    _closeEntitySearchPopover(kind: 'voice' | 'context'): void {
        if (kind === 'voice') {
            this._voiceSearchOpen = false;
        } else {
            this._contextSearchOpen = false;
        }
    }

    _renderEntityPickerPopover(kind: 'voice' | 'context', loading: boolean, queryMinLen: number, emptyKey: string, rows: Record<string, unknown>[], onPick: (item: Record<string, unknown>) => void, noRowsKey: string): unknown {
        const open = kind === 'voice' ? this._voiceSearchOpen : this._contextSearchOpen;
        let body: unknown;
        if (loading === true) {
            body = html`<div class="mention-empty">${this.t('note_edit.mention_searching')}</div>`;
        } else {
            const q = kind === 'voice'
                ? (typeof this._voiceSearchQuery === 'string' ? this._voiceSearchQuery.trim() : '')
                : (typeof this._contextSearchQuery === 'string' ? this._contextSearchQuery.trim() : '');
            if (typeof queryMinLen === 'number' && queryMinLen > 0 && q.length < queryMinLen) {
                body = html`<div class="mention-empty">${this.t(emptyKey)}</div>`;
            } else if (!Array.isArray(rows) || rows.length === 0) {
                const key = typeof noRowsKey === 'string' && noRowsKey.length > 0
                    ? noRowsKey
                    : 'note_edit.entity_search_none';
                body = html`<div class="mention-empty">${this.t(key)}</div>`;
            } else {
                body = rows.map(
                    (item) => html`
                        <button type="button" class="mention-row" @click=${() => onPick(item)}>
                            <span class="mention-row-lead">
                                <platform-icon name=${this._pickerIconNameForItem(item)} size="16"></platform-icon>
                            </span>
                            <span class="mention-row-body">
                                <span class="mention-name">${typeof item.name === 'string' ? item.name : ''}</span>
                                <span class="mention-type">${this._pickerTypeLabelForItem(item)}</span>
                            </span>
                        </button>
                    `,
                );
            }
        }
        return html`
            <platform-popover
                trigger="manual"
                role="listbox"
                placement="bottom-start"
                match-width
                offset="4"
                .anchor=${this._entitySearchAnchor(kind)}
                ?open=${open}
                @popover-dismiss=${() => this._closeEntitySearchPopover(kind)}
            >
                <div class="mention-popover--entity-list">${body}</div>
            </platform-popover>
        `;
    }

    _runVoiceEntitySearch() {
        const q = typeof this._voiceSearchQuery === 'string' ? this._voiceSearchQuery.trim() : '';
        if (q.length === 0) {
            this._voiceSearchResults = [];
            this._voiceSearchLoading = false;
            this._voiceSearchFilteredNoMatch = false;
            return;
        }
        this._voiceSearchLoading = true;
        this._voiceSearchFilteredNoMatch = false;
        const payload: Record<string, unknown> = { query: q, limit: 22 };
        const ns = this._currentNamespaceForSearch();
        if (typeof ns === 'string' && ns.length > 0) {
            payload.namespace = ns;
        }
        this._entitySearchPurpose = 'voice';
        this._voiceSearchRequestId = this._dispatchEntitySearchRequested(payload);
    }

    _runContextEntitySearch() {
        const q = typeof this._contextSearchQuery === 'string' ? this._contextSearchQuery.trim() : '';
        if (q.length === 0) {
            this._contextSearchResults = [];
            this._contextSearchLoading = false;
            this._contextSearchFilteredNoMatch = false;
            return;
        }
        this._contextSearchLoading = true;
        this._contextSearchFilteredNoMatch = false;
        const payload: Record<string, unknown> = { query: q, limit: 22 };
        const ns = this._currentNamespaceForSearch();
        if (typeof ns === 'string' && ns.length > 0) {
            payload.namespace = ns;
        }
        this._entitySearchPurpose = 'context';
        this._contextSearchRequestId = this._dispatchEntitySearchRequested(payload);
    }

    _onVoiceSearchInput(e: CustomEvent<{ value: string }>): void {
        const value = e.detail.value;
        this._voiceSearchQuery = value;
        this._voiceSearchOpen = true;
        if (this._voiceSearchDeb !== null) {
            clearTimeout(this._voiceSearchDeb);
            this._voiceSearchDeb = null;
        }
        this._voiceSearchDeb = setTimeout(() => {
            this._voiceSearchDeb = null;
            this._runVoiceEntitySearch();
        }, 220);
    }

    _onContextSearchInput(e: CustomEvent<{ value: string }>): void {
        const value = e.detail.value;
        this._contextSearchQuery = value;
        this._contextSearchOpen = true;
        if (this._contextSearchDeb !== null) {
            clearTimeout(this._contextSearchDeb);
            this._contextSearchDeb = null;
        }
        this._contextSearchDeb = setTimeout(() => {
            this._contextSearchDeb = null;
            this._runContextEntitySearch();
        }, 220);
    }

    _onPickVoiceSearchItem(item: Record<string, unknown>): void {
        if (!item || typeof item.entity_id !== 'string' || item.entity_id.length === 0) {
            return;
        }
        this._editVoiceEntityId = item.entity_id;
        const label = typeof item.name === 'string' && item.name.length > 0 ? item.name : item.entity_id;
        this._voiceSearchQuery = label;
        this._voiceSearchOpen = false;
    }

    _onPickContextSearchItem(item: Record<string, unknown>): void {
        if (!item || typeof item.entity_id !== 'string' || item.entity_id.length === 0) {
            return;
        }
        this._editContextEntityId = item.entity_id;
        const label = typeof item.name === 'string' && item.name.length > 0 ? item.name : item.entity_id;
        this._contextSearchQuery = label;
        this._contextSearchOpen = false;
    }

    _subtypeEnumConfig(subtypes: readonly string[]): { values: { value: string; label: string }[] } {
        if (!Array.isArray(subtypes)) {
            throw new Error('NetworkleNoteCardView._subtypeEnumConfig: subtypes must be an array');
        }
        const values = [{ value: '', label: this.t('note_edit.subtype_plain') }];
        for (let i = 0; i < subtypes.length; i += 1) {
            const tid = subtypes[i];
            if (typeof tid !== 'string') {
                throw new Error('NetworkleNoteCardView._subtypeEnumConfig: subtype id must be a string');
            }
            values.push({ value: tid, label: this._subtypeNameByTypeId(tid) });
        }
        return { values };
    }

    _onEditSubtypeChange(e: CustomEvent) {
        const v = e.detail.value;
        if (typeof v !== 'string') {
            throw new Error('NetworkleNoteCardView._onEditSubtypeChange: expected string detail.value');
        }
        this._editSubtype = v;
    }

    _onEditDateChange(e: CustomEvent) {
        const v = e.detail.value;
        if (v === null || v === undefined) {
            this._editDate = '';
            return;
        }
        if (typeof v !== 'string') {
            throw new Error('NetworkleNoteCardView._onEditDateChange: expected string or null detail.value');
        }
        this._editDate = v;
    }

    _onClearVoicePick() {
        this._editVoiceEntityId = '';
        this._voiceSearchQuery = '';
        this._voiceSearchResults = [];
        this._voiceSearchOpen = false;
        this._voiceSearchFilteredNoMatch = false;
    }

    _onClearContextPick() {
        this._editContextEntityId = '';
        this._contextSearchQuery = '';
        this._contextSearchResults = [];
        this._contextSearchOpen = false;
        this._contextSearchFilteredNoMatch = false;
    }

    _renderEditNoteSemantics() {
        const subtypes = this._noteFamilySubtypeSelectableIdsSorted();
        const showVoice = this._showNoteVoiceAuthorUi() === true && this._voiceTargetTypeIdSet().size > 0;
        const showContext = this._contextAnchorTypeIdSet().size > 0;
        if (subtypes.length === 0 && !showVoice && !showContext) {
            return html``;
        }
        return html`
            <div class="note-semantics-edit">
                ${subtypes.length > 0
                    ? html`
                        <div class="semantics-field">
                            <platform-field
                                type="enum"
                                mode="edit"
                                .label=${this.t('note_edit.field_note_kind')}
                                .config=${this._subtypeEnumConfig(subtypes)}
                                .value=${this._editSubtype}
                                @change=${this._onEditSubtypeChange}
                            ></platform-field>
                        </div>
                    `
                    : ''}
                ${showVoice
                    ? html`
                        <div class="semantics-field entity-search-wrap--voice">
                            <platform-field type="string" mode="edit"
                                .label=${this.t('note_edit.field_voice_author')}
                                .placeholder=${this.t('note_edit.voice_author_search')}
                                .value=${this._voiceSearchQuery}
                                @focus=${() => { this._voiceSearchOpen = true; this._runVoiceEntitySearch(); }}
                                @change=${this._onVoiceSearchInput}
                            >
                                ${this._editVoiceEntityId.length > 0 ? html`
                                    <button type="button" slot="suffix" class="semantics-clear"
                                        aria-label=${this.t('graph.search_clear')} @click=${this._onClearVoicePick}>
                                        <platform-icon name="close" size="12"></platform-icon>
                                    </button>
                                ` : nothing}
                            </platform-field>
                            ${this._voiceSearchOpen
                                ? this._renderEntityPickerPopover(
                                    'voice',
                                    this._voiceSearchLoading,
                                    0,
                                    'note_edit.entity_search_min',
                                    this._voiceSearchResults,
                                    (it) => this._onPickVoiceSearchItem(it),
                                    this._voiceSearchFilteredNoMatch === true
                                        ? 'note_edit.entity_search_none_matching_voice'
                                        : 'note_edit.entity_search_none',
                                )
                                : ''}
                        </div>
                    `
                    : ''}
                ${showContext
                    ? html`
                        <div class="semantics-field entity-search-wrap--context">
                            <platform-field type="string" mode="edit"
                                .label=${this.t('note_edit.field_context_anchor')}
                                .placeholder=${this._contextAnchorSearchPlaceholder()}
                                .value=${this._contextSearchQuery}
                                @focus=${() => { this._contextSearchOpen = true; this._runContextEntitySearch(); }}
                                @change=${this._onContextSearchInput}
                            >
                                ${this._editContextEntityId.length > 0 ? html`
                                    <button type="button" slot="suffix" class="semantics-clear"
                                        aria-label=${this.t('graph.search_clear')} @click=${this._onClearContextPick}>
                                        <platform-icon name="close" size="12"></platform-icon>
                                    </button>
                                ` : nothing}
                            </platform-field>
                            ${this._contextSearchOpen
                                ? this._renderEntityPickerPopover(
                                    'context',
                                    this._contextSearchLoading,
                                    0,
                                    'note_edit.entity_search_min',
                                    this._contextSearchResults,
                                    (it) => this._onPickContextSearchItem(it),
                                    this._contextSearchFilteredNoMatch === true
                                        ? 'note_edit.entity_search_none_matching_anchor'
                                        : 'note_edit.entity_search_none',
                                )
                                : ''}
                        </div>
                    `
                    : ''}
            </div>
        `;
    }

    _scopeStamp() {
        const attrs = this.note?.attributes;
        if (!isPlainRecord(attrs)) {
            return null;
        }
        const scope = attrs.scope;
        if (typeof scope !== 'string' || !['agent', 'user', 'session'].includes(scope)) {
            return null;
        }
        const details: string[] = [];
        if (scope === 'user' && typeof attrs.subject_user_id === 'string' && attrs.subject_user_id.length > 0) {
            details.push(attrs.subject_user_id);
        }
        if (scope === 'session' && typeof attrs.session_id === 'string' && attrs.session_id.length > 0) {
            details.push(attrs.session_id);
        }
        const icon = scope === 'user' ? 'user' : scope === 'session' ? 'clock' : 'users';
        return { scope, icon, details: details.join(' · ') };
    }

    _renderViewNoteMetaRibbon() {
        const chipsData = this._voiceContextChips();
        const voice = chipsData.voice;
        const contextChip = chipsData.context;
        const subtypeId =
            this.note !== null && typeof this.note.entity_subtype === 'string' && this.note.entity_subtype.length > 0
                ? this.note.entity_subtype
                : '';
        const subtypeReadable = subtypeId.length > 0 ? this._subtypeNameByTypeId(subtypeId) : '';
        const scopeStamp = this._scopeStamp();
        const hasChips = voice !== null || contextChip !== null || subtypeReadable.length > 0 || scopeStamp !== null;
        if (!hasChips) {
            return html``;
        }
        return html`
            <div class="view-meta-ribbon">
                ${scopeStamp !== null
                    ? html`<span
                        class="meta-pill scope-pill scope-pill-${scopeStamp.scope}"
                        data-scope-stamp=${scopeStamp.scope}
                        title=${scopeStamp.details.length > 0 ? scopeStamp.details : this.t(`note_edit.scope_${scopeStamp.scope}`)}
                    >
                        <platform-icon name=${scopeStamp.icon} size="12"></platform-icon>
                        ${this.t(`note_edit.scope_${scopeStamp.scope}`)}
                    </span>`
                    : ''}
                ${subtypeReadable.length > 0
                    ? html`<span class="meta-pill kind-pill">${subtypeReadable}</span>`
                    : ''}
                ${voice !== null
                    ? html`
                        <button
                            type="button"
                            class="meta-pill"
                            @click=${() => this._emitEntityOpen(voice.entity_id)}
                            title=${this.t('note_edit.field_voice_author')}
                        >
                            <platform-icon
                                name=${this._pickerIconNameForItem(voice)}
                                size="12"
                            ></platform-icon>
                            ${voice.label}
                        </button>
                    `
                    : ''}
                ${contextChip !== null
                    ? html`
                        <button
                            type="button"
                            class="meta-pill context-pill"
                            @click=${() => this._emitEntityOpen(contextChip.entity_id)}
                            title=${this.t('note_edit.field_context_anchor')}
                        >
                            <platform-icon
                                name=${this._pickerIconNameForItem(contextChip)}
                                size="12"
                            ></platform-icon>
                            ${contextChip.label}
                        </button>
                    `
                    : ''}
            </div>
        `;
    }

    _renderMentionPopover() {
        let body: unknown;
        if (this._mentionLoading) {
            body = html`<div class="mention-empty">${this.t('note_edit.mention_searching')}</div>`;
        } else if (this._mentionQuery.length === 0) {
            body = html`<div class="mention-empty">${this.t('note_edit.mention_min_query')}</div>`;
        } else if (this._mentionResults.length === 0) {
            body = html`<div class="mention-empty">${this.t('note_edit.mention_no_results')}</div>`;
        } else {
            body = this._mentionResults.map((item, index) => html`
                <button
                    type="button"
                    class="mention-row" role="option"
                    aria-selected=${String(this._mentionIndex === index)}
                    @click=${() => this._onMentionPick(item)}
                >
                    <span class="mention-row-lead">
                        <platform-icon name=${this._pickerIconNameForItem(item)} size="16"></platform-icon>
                    </span>
                    <span class="mention-row-body">
                        <span class="mention-name">${typeof item.name === 'string' ? item.name : ''}</span>
                        <span class="mention-type">${this._pickerTypeLabelForItem(item)}</span>
                    </span>
                </button>
            `);
        }
        return html`
            <platform-popover
                trigger="manual"
                role="listbox"
                placement="bottom-start"
                offset="4"
                .anchor=${this._mentionAnchorRect ?? this._entitySearchAnchor('mention')}
                ?open=${this._mentionOpen}
                @popover-dismiss=${() => this._closeMention()}
            >
                <div class="mention-popover--entity-list">${body}</div>
            </platform-popover>
        `;
    }

    _onMentionPick(item: Record<string, unknown>): void {
        if (this._mentionTriggerIndex < 0) return;
        const from = this._mentionTriggerIndex;
        const to = typeof this._mentionToIndex === 'number' && this._mentionToIndex >= from
            ? this._mentionToIndex
            : from + 1 + this._mentionQuery.length;
        const before = this._editDescription.slice(0, from);
        const after = this._editDescription.slice(to);
        const name = item.name;
        const entityId = item.entity_id;
        if (typeof name !== 'string' || name.length === 0 || typeof entityId !== 'string' || entityId.length === 0) {
            throw new Error('NetworkleNoteCardView: mention entity required');
        }
        const insert = `@[${name}](${entityId}) `;
        const next = `${before}${insert}${after}`;
        this._editDescription = next;
        this._queueWriting();
        this._mentionedEntityIds = new Set(this._mentionedEntityIds);
        this._mentionedEntityIds.add(entityId);
        this._closeMention();
        const editor = this.renderRoot.querySelector('platform-markdown-editor.description-md-editor');
        if (!(editor instanceof PlatformMarkdownEditor)) {
            throw new Error('note-card: markdown editor required');
        }
        editor.setValue(next);
        editor.focusAt(before.length + insert.length);
    }

    _onTagsChange(e: CustomEvent) {
        const next = e.detail && Array.isArray(e.detail.value) ? e.detail.value : null;
        if (next === null) {
            throw new Error('NetworkleNoteCardView._onTagsChange: expected array detail.value');
        }
        this._editTags = next;
    }

    _onUploadClick(mode: string = 'edit'): void {
        if (mode !== 'view' && mode !== 'edit') {
            throw new Error('NetworkleNoteCardView._onUploadClick: mode must be "view" or "edit"');
        }
        this._uploadTargetMode = mode;
        const input = this.renderRoot.querySelector('[data-role="note-attachment-input"]');
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('NetworkleNoteCardView._onUploadClick: attachment input not found');
        }
        input.click();
    }

    _onUploadFiles(e: Event): void {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
            throw new Error('note-card: attachment input required');
        }
        const fileList = target.files;
        if (fileList === null || fileList === undefined) return;
        const files = Array.from(fileList);
        const targetMode = this._uploadTargetMode;
        if (targetMode === 'view') {
            if (!this.note || typeof this.note.entity_id !== 'string' || this.note.entity_id.length === 0) {
                throw new Error('NetworkleNoteCardView._onUploadFiles: note.entity_id required for view upload');
            }
            for (const file of files) {
                this._attachmentUpload.run({
                    entity_id: this.note.entity_id,
                    file,
                    entity_type: 'note',
                    entity_title:
                        typeof this.note.name === 'string' && this.note.name.length > 0
                            ? this.note.name
                            : this.note.entity_id,
                });
            }
        } else {
            for (const file of files) {
                const spec = buildPlatformAuxiliaryFileCreateSpecJson({
                    retentionKind: 'platform_default',
                });
                this._fileUpload.run({ file, spec });
            }
        }
        this._uploadTargetMode = 'edit';
        target.value = '';
    }
    _onRemoveAttachment(fileId: unknown): void {
        this._editAttachmentIds = this._editAttachmentIds.filter((id) => id !== fileId);
    }

    _viewAttachments() {
        const attachments = Array.isArray(this.card?.attachments) ? this.card.attachments : [];
        return attachments.map((item) => {
            const attachmentId = typeof item.document_id === 'string' ? item.document_id : '';
            const filename = typeof item.filename === 'string' && item.filename.length > 0
                ? item.filename
                : attachmentId;
            const metadata = item && typeof item.metadata === 'object' && item.metadata !== null
                ? item.metadata
                : {};
            const contentType = typeof metadata.content_type === 'string' ? metadata.content_type : '';
            const sizeBytes = typeof item.size_bytes === 'number'
                ? item.size_bytes
                : (typeof metadata.size_bytes === 'number'
                    ? metadata.size_bytes
                    : (typeof metadata.file_size === 'number' ? metadata.file_size : 0));
            const downloadUrl = typeof item.download_url === 'string' && item.download_url.length > 0
                ? item.download_url
                : (typeof item.url === 'string' ? item.url : '');
            return {
                id: attachmentId,
                filename,
                sizeBytes,
                status: typeof item.status === 'string' ? item.status : '',
                downloadUrl,
                contentType,
                canDelete: attachmentId.length > 0,
            };
        });
    }

    _editAttachments() {
        const viewMap = new Map<string, Record<string, unknown>>();
        for (const item of this._viewAttachments()) {
            if (item.id.length > 0) {
                viewMap.set(item.id, item);
            }
        }
        return this._editAttachmentIds.map((fileId) => {
            const stored = this._editAttachmentsMeta[fileId];
            const localMeta = isPlainRecord(stored) ? stored : null;
            const cardItem = viewMap.get(fileId);
            const filename = localMeta && typeof localMeta.name === 'string' && localMeta.name.length > 0
                ? localMeta.name
                : (cardItem ? cardItem.filename : fileId);
            const localSize = localMeta && typeof localMeta.size === 'number'
                ? localMeta.size
                : (localMeta && typeof localMeta.file_size === 'number' ? localMeta.file_size : 0);
            const sizeBytes = localSize > 0
                ? localSize
                : (cardItem ? cardItem.sizeBytes : 0);
            const contentType = localMeta && typeof localMeta.content_type === 'string'
                ? localMeta.content_type
                : (cardItem ? cardItem.contentType : '');
            const downloadUrl = localMeta && typeof localMeta.download_url === 'string'
                ? localMeta.download_url
                : (cardItem ? cardItem.downloadUrl : '');
            return {
                id: fileId,
                filename,
                sizeBytes,
                status: cardItem ? cardItem.status : '',
                downloadUrl,
                contentType,
                canDelete: true,
            };
        });
    }

    _attachmentItemsForMode(mode: string): Record<string, unknown>[] {
        if (mode === 'edit') {
            return this._editAttachments();
        }
        return this._viewAttachments();
    }

    _openAttachmentsPopover(mode: string): void {
        this._cancelAttachmentsPopoverClose();
        this._attachmentsPopoverMode = mode;
        this._attachmentsPopoverOpen = true;
    }

    _closeAttachmentsPopover() {
        this._cancelAttachmentsPopoverClose();
        this._attachmentsPopoverOpen = false;
        this._attachmentsPopoverMode = '';
    }

    _scheduleAttachmentsPopoverClose() {
        this._cancelAttachmentsPopoverClose();
        this._attachmentsPopoverCloseTimer = setTimeout(() => {
            this._attachmentsPopoverCloseTimer = null;
            this._closeAttachmentsPopover();
        }, 140);
    }

    _cancelAttachmentsPopoverClose() {
        if (this._attachmentsPopoverCloseTimer === null) {
            return;
        }
        clearTimeout(this._attachmentsPopoverCloseTimer);
        this._attachmentsPopoverCloseTimer = null;
    }

    _onAttachmentsFocusOut(event: FocusEvent): void {
        const next = event.relatedTarget;
        const current = event.currentTarget;
        if (next instanceof Node && current instanceof HTMLElement && current.contains(next)) {
            return;
        }
        this._closeAttachmentsPopover();
    }

    _openAttachmentItem(item: Record<string, unknown>): void {
        if (!item || typeof item !== 'object') return;
        if (typeof item.id === 'string' && item.id.length > 0) {
            this.openFile({
                file_id: item.id,
                original_name: item.filename,
                content_type: item.contentType,
                file_size: item.sizeBytes,
                url: item.downloadUrl,
            }, { source: 'networkle_note_attachment' });
            return;
        }
        if (typeof item.downloadUrl === 'string' && item.downloadUrl.length > 0) {
            window.open(item.downloadUrl, '_blank', 'noopener');
        }
    }

    _onAttachmentRowKeydown(event: KeyboardEvent, item: Record<string, unknown>): void {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        this._openAttachmentItem(item);
    }

    _onDeleteViewAttachment(attachmentId: unknown): void {
        if (!this.note || typeof this.note.entity_id !== 'string' || this.note.entity_id.length === 0) {
            throw new Error('NetworkleNoteCardView._onDeleteViewAttachment: note entity_id required');
        }
        if (typeof attachmentId !== 'string' || attachmentId.length === 0) {
            throw new Error('NetworkleNoteCardView._onDeleteViewAttachment: attachmentId required');
        }
        this._attachmentDelete.run({
            entity_id: this.note.entity_id,
            attachment_id: attachmentId,
        });
    }

    _onDeleteEditAttachment(attachmentId: unknown): void {
        if (typeof attachmentId !== 'string' || attachmentId.length === 0) {
            throw new Error('NetworkleNoteCardView._onDeleteEditAttachment: attachmentId required');
        }
        this._editAttachmentIds = this._editAttachmentIds.filter((id) => id !== attachmentId);
    }

    _renderAttachmentsHeaderButton(mode: string): unknown {
        const count = this._attachmentItemsForMode(mode).length;
        const editMode = mode === 'edit';
        const isOpen = this._attachmentsPopoverOpen && this._attachmentsPopoverMode === mode;
        const buttonTitle = editMode ? this.t('note_edit.attachment_add') : this.t('note_view.action_attachments');
        const handleClick = () => {
            if (isOpen) {
                this._closeAttachmentsPopover();
            }
            this._onUploadClick(mode);
        };
        return html`
            <div
                class="attachments-menu"
                @mouseenter=${() => this._openAttachmentsPopover(mode)}
                @mouseleave=${() => this._scheduleAttachmentsPopoverClose()}
                @focusin=${() => this._openAttachmentsPopover(mode)}
                @focusout=${this._onAttachmentsFocusOut}
            >
                <button
                    type="button"
                    class="round-btn"
                    title=${buttonTitle}
                    aria-haspopup="menu"
                    aria-expanded=${String(isOpen)}
                    @click=${handleClick}
                >
                    <platform-icon name="paperclip" size="20"></platform-icon>
                    ${count > 0 ? html`<span class="attachments-badge">${count}</span>` : nothing}
                </button>
                ${isOpen ? this._renderAttachmentsPopover(mode) : nothing}
            </div>
        `;
    }

    _renderAttachmentRow(item: Record<string, unknown>, mode: string): unknown {
        if (mode !== 'view' && mode !== 'edit') {
            throw new Error('NetworkleNoteCardView._renderAttachmentRow: mode must be "view" or "edit"');
        }
        const status = item.status;
        const attachmentId = item.id;
        const downloadUrl = item.downloadUrl;
        if (typeof status !== 'string' || typeof attachmentId !== 'string' || typeof downloadUrl !== 'string') {
            throw new Error('NetworkleNoteCardView: attachment row required');
        }
        const iconName = _resolveAttachmentIconName(item.filename, item.contentType);
        const metaParts = [];
        const bytes = formatBytes(item.sizeBytes);
        if (bytes.length > 0) metaParts.push(bytes);
        if (status.length > 0) metaParts.push(status);
        const metaText = metaParts.join(' · ');
        return html`
            <div
                class="attachments-popover-row"
                role="button"
                tabindex="0"
                @click=${() => this._openAttachmentItem(item)}
                @keydown=${(event: KeyboardEvent) => this._onAttachmentRowKeydown(event, item)}
            >
                <platform-icon file-icon name=${iconName} size="16"></platform-icon>
                <div class="attachments-popover-info">
                    <p class="attachments-popover-name">${item.filename}</p>
                    <p class="attachments-popover-meta">${metaText}</p>
                </div>
                <div class="attachments-popover-actions">
                    ${attachmentId.length > 0 || downloadUrl.length > 0 ? html`
                        <button
                            type="button"
                            class="attachment-action-btn"
                            title=${this.t('note_view.download')}
                            @click=${(event: MouseEvent) => {
                                event.stopPropagation();
                                this._openAttachmentItem(item);
                            }}
                        >
                            <platform-icon name="import" size="14"></platform-icon>
                        </button>
                    ` : nothing}
                    ${item.canDelete ? html`
                        <button
                            type="button"
                            class="attachment-action-btn"
                            title=${mode === 'edit'
                                ? this.t('note_edit.attachment_remove')
                                : this.t('note_view.attachment_remove')}
                            @click=${(event: MouseEvent) => {
                                event.stopPropagation();
                                if (mode === 'edit') {
                                    this._onDeleteEditAttachment(item.id);
                                } else {
                                    this._onDeleteViewAttachment(item.id);
                                }
                            }}
                        >
                            <platform-icon name="trash" size="14"></platform-icon>
                        </button>
                    ` : nothing}
                </div>
            </div>
        `;
    }

    _renderAttachmentsPopover(mode: string): unknown {
        const items = this._attachmentItemsForMode(mode);
        return html`
            <div
                class="attachments-popover"
                role="menu"
                @mouseenter=${() => this._cancelAttachmentsPopoverClose()}
                @mouseleave=${() => this._scheduleAttachmentsPopoverClose()}
            >
                ${items.length === 0
                    ? html`<div class="attachments-popover-empty">${this.t('note_view.attachments_empty_popover')}</div>`
                    : items.map((item) => this._renderAttachmentRow(item, mode))}
            </div>
        `;
    }

    _validateEdit() {
        const hasAttachments = this._editAttachmentIds.length > 0;
        if (this._editName.trim().length === 0 && this._editDescription.trim().length === 0 && !hasAttachments) {
            return this.t('note_edit.err_name_or_description_required');
        }
        return null;
    }

    _attachNoteSemanticsToBody(body: Record<string, unknown>, isCreate: boolean): void {
        const st = typeof this._editSubtype === 'string' ? this._editSubtype.trim() : '';
        if (!isCreate) {
            body.entity_subtype = st.length > 0 ? st : null;
        } else if (st.length > 0) {
            body.entity_subtype = st;
        }
        const allowVoice = this._showNoteVoiceAuthorUi() === true && this._voiceTargetTypeIdSet().size > 0;
        if (allowVoice) {
            const v = typeof this._editVoiceEntityId === 'string' ? this._editVoiceEntityId.trim() : '';
            body.voice_entity_id = v.length > 0 ? v : null;
        }
        if (this._contextAnchorTypeIdSet().size > 0) {
            const c = typeof this._editContextEntityId === 'string' ? this._editContextEntityId.trim() : '';
            body.context_entity_id = c.length > 0 ? c : null;
        }
    }

    _buildEditBody(isCreate: boolean): Record<string, unknown> {
        const noteDate = this._editDate.length > 0 ? this._editDate : calendarToday().toString();
        const body: Record<string, unknown> = {
            name: this._editName.trim().length > 0 ? this._editName.trim() : this.t('note_page.untitled'),
            description: this._editDescription.trim().length > 0 ? this._editDescription.trim() : null,
            attributes: {},
            tags: this._editTags,
            attachment_ids: this._editAttachmentIds,
            note_date: noteDate,
        };
        const mentionedIds = [...this._mentionedEntityIds];
        if (mentionedIds.length > 0) {
            body.mentioned_entity_ids = mentionedIds;
        }
        this._attachNoteSemanticsToBody(body, Boolean(isCreate));
        return body;
    }

    _savePending(): boolean {
        return this.note === null ? this._entities.createInFlight : this._updateOp.busy;
    }

    _onEditorKeydown(event: KeyboardEvent): void {
        if (event.defaultPrevented || event.isComposing) return;
        if (this._mentionOpen && event.target instanceof PlatformMarkdownEditor) {
            this._onMentionKeydown(event);
            return;
        }
        if (event.key !== 'Enter') return;
        if (event.ctrlKey || event.metaKey) {
            if (!(event.target instanceof HTMLElement)
                || !event.target.matches('.title-input, .description-md-editor')) return;
            event.preventDefault();
            event.stopPropagation();
            if (!event.repeat) {
                if (this._writing) void this._finishWriting();
                else this._onSaveEdit();
            }
        } else if (event.target instanceof HTMLTextAreaElement && event.target.classList.contains('title-input')) {
            event.preventDefault();
            this.renderRoot.querySelector<PlatformMarkdownEditor>('.description-md-editor')?.focusAt(0);
        }
    }

    async _onSaveEdit() {
        if (this._savePending() || this._fileUpload.busy) return;
        const error = this._validateEdit();
        if (typeof error === 'string') {
            this._formError = error;
            return;
        }
        this._formError = '';
        if (this.note === null) {
            const namespace = this.defaultNamespace;
            if (typeof namespace !== 'string' || namespace.length === 0) {
                this._formError = this.t('note_edit.err_namespace_required');
                return;
            }
            const id = this._draftId;
            this._flushDraft();
            const createdId = await this._entities.createAndWait({
                entity_type: NOTE_ROOT_ENTITY_TYPE_ID,
                namespace,
                ...this._buildEditBody(true),
            });
            if (createdId === null) {
                if (this._draftId === id) {
                    const error = this._entities.lastError.create;
                    this._formError = error ? error : this.t('note_edit.err_save');
                }
                return;
            }
            if (id) this._clearDraft(id);
            if (!this.isConnected || this._draftId !== id || this.note !== null) return;
            this.emit('created', { entity: this._entities.byId[createdId] });
            return;
        }
        const noteId = this.note.entity_id;
        const result = await this._updateOp.run({ entity_id: noteId, ...this._buildEditBody(false) });
        if (!this.isConnected || this.note?.entity_id !== noteId || this.mode !== 'edit') return;
        if (result === null) {
            this._formError = this._updateOp.error ? this._updateOp.error : this.t('note_edit.err_save');
            return;
        }
        this.emit('saved', { entity: result });
    }

    private _clearDraft(id: string): void {
        if (this._draftId === id) {
            clearTimeout(this._draftTimer);
            this._draftFinished = true;
            this._draftStatus = '';
        }
        if (!writeNoteDraft(id, null)) {
            this.toast('note_edit.draft_unavailable', { type: 'warning' });
        }
    }

    async _onCancelEdit() {
        if (this.note === null && this._hasDraft()) {
            const id = this._draftId;
            const agreed = await platformConfirm(this.t('note_edit.discard_hint'), {
                title: this.t('note_edit.discard_title'), variant: 'danger', confirmVariant: 'danger',
                confirmText: this.t('note_edit.discard'), cancelText: this.t('cancel', {}, 'common'),
            });
            if (!agreed || !this.isConnected || this._draftId !== id || this._savePending()) return;
        }
        if (this._draftId) this._clearDraft(this._draftId);
        this.emit('cancel');
    }

    _noteNeighborRows() {
        if (this.card === null || this.note === null || typeof this.note.entity_id !== 'string') {
            return [];
        }
        const edges = extractNeighborEdges(this.card, this.note.entity_id);
        return edges.map(({ rel, otherId, otherEntity, isOutgoing }) => ({
            relationshipId: rel.relationship_id,
            otherId,
            otherEntity,
            relationshipTypeLabel: this._relationshipTypeLabel(rel.relationship_type),
            directionText: isOutgoing
                ? `${this.t('note_view.this_note')} →`
                : `${this.t('note_view.this_note')} ←`,
            weight: typeof rel.weight === 'number' && Number.isFinite(rel.weight) ? rel.weight : null,
            confidencePercent: relationshipConfidencePercent(rel),
            scorePercent: searchScorePercent(otherEntity),
        }));
    }

    _renderNoteGraphInlineSection() {
        if (!this.note || typeof this.note !== 'object') {
            return nothing;
        }
        const noteIdRaw = this.note.entity_id;
        const noteId = typeof noteIdRaw === 'string' ? noteIdRaw.trim() : '';
        if (noteId.length === 0) {
            return nothing;
        }
        const entityNs =
            typeof this.note.namespace === 'string' && this.note.namespace.length > 0
                ? this.note.namespace
                : '';
        const graphState = this._graphView.value;
        if (graphState === null || graphState === undefined) {
            throw new Error('note-card: graph view missing');
        }
        const vm = graphState.viewMode;
        return html`
            <div class="note-graph-preview-host">
                <networkle-mini-graph
                    fill-container
                    embed-chrome
                    show-view-mode-toggle
                    .entityId=${noteId}
                    namespace=${entityNs}
                    .viewMode=${vm}
                    @view-mode-request=${(e: CustomEvent) => {
                        const d = e.detail;
                        const next = d && typeof d.viewMode === 'string' ? d.viewMode.trim() : '';
                        if (next !== 'mindmap' && next !== '3d') {
                            throw new Error('NoteCardView: view-mode-request requires viewMode mindmap|3d');
                        }
                        this._graphView.setViewMode({ viewMode: next });
                    }}
                    @entity-open=${(e: CustomEvent) =>
                        this._emitEntityOpen(e.detail.entityId, e.detail.entity_type)}
                ></networkle-mini-graph>
            </div>
        `;
    }

    _renderNeighborsSection() {
        const rows = this._noteNeighborRows();
        return html`
            <section class="neighbors-section">
                <h3 class="card-title" style="margin-bottom: var(--space-4);">${this.t('entity_card.related_objects_section')}</h3>
                <networkle-related-neighbor-rows
                    .rows=${rows}
                    .entityTypeRows=${this._entityTypeItems()}
                    .emptyText=${this.t('note_view.no_neighbors')}
                    .showRemove=${false}
                    @entity-open=${(e: CustomEvent) =>
                        this._emitEntityOpen(e.detail.entityId, e.detail.entity_type)}
                ></networkle-related-neighbor-rows>
            </section>
        `;
    }

    _renderMobileHeaderPanel(summaryText: string, summaryTime: string, summaryEntities: readonly string[]): unknown {
        if (this.mobileHeaderPanel === 'summary') {
            return this._renderSummaryCard(summaryText, summaryTime, summaryEntities);
        }
        if (this.mobileHeaderPanel === 'neighbors') {
            return this._renderNeighborsSection();
        }
        return nothing;
    }

    _noteTasks() {
        const cardRelated = this.card !== null && Array.isArray(this.card.related_entities)
            ? this.card.related_entities
            : [];
        return cardRelated.filter((e) => e && entityKind(e) === 'task');
    }

    private async _unlinkTask(relationshipId: string): Promise<void> {
        const noteId = this.note?.entity_id;
        if (!noteId || this._relationships.isBusy(relationshipId)) return;
        const removed = await this._relationships.removeAndWait(relationshipId);
        if (removed && this.note?.entity_id === noteId) this.emit('task-links-changed');
    }

    private async _addTask(): Promise<void> {
        const noteId = this.note?.entity_id;
        const namespace = this.note?.namespace;
        const text = this._taskText.trim();
        if (!text || typeof noteId !== 'string' || typeof namespace !== 'string'
            || this._entities.createInFlight || this._relationships.createInFlight) return;
        const previous = this._unlinkedTask;
        const id = previous?.text === text ? previous.id : await this._entities.createAndWait({
            entity_type: 'task', namespace, name: text, description: null, attributes: {},
        });
        if (typeof id !== 'string') return;
        const linked = await this._relationships.createAndWait({
            source_entity_id: noteId, target_entity_id: id, relationship_type: 'related_to', namespace,
        });
        if (this.note?.entity_id !== noteId) return;
        if (linked === null) {
            this._unlinkedTask = { id, text };
            return;
        }
        this._unlinkedTask = null;
        this._taskText = '';
        this.emit('task-links-changed');
    }

    _renderEditHeaderActionsContent() {
        const isCreate = this.note === null;
        const busy = this._savePending();
        const uploading = this._fileUpload.busy;
        const label = busy ? this.t('note_edit.action_saving')
            : isCreate ? this.t('note_edit.action_create') : this.t('note_edit.action_save');
        return html`
            ${this._renderAttachmentsHeaderButton('edit')}
            <button
                type="button"
                class="round-btn"
                title=${this.t('note_edit.action_cancel')}
                @click=${() => this._onCancelEdit()}
                ?disabled=${busy}
            >
                <platform-icon name="close" size="20"></platform-icon>
            </button>
            <button
                type="button"
                class="pill-btn"
                aria-label=${label}
                aria-keyshortcuts="Control+Enter Meta+Enter"
                ?disabled=${busy || uploading}
                @click=${() => this._onSaveEdit()}
            >
                ${busy
                    ? html`<platform-spinner size="16"></platform-spinner>`
                    : html`<platform-icon name="save" size="16"></platform-icon>`}
                <span>${label}</span>
            </button>
        `;
    }

    /**
     * @param {boolean} includeDesktopGraphToggle — на мобилке в шапке страницы граф отдельно; в карточке на узком экране не дублировать.
     */
    _renderViewHeaderActionsContent(includeDesktopGraphToggle: boolean): unknown {
        const panelGraph = this.mobileHeaderPanel === 'graph';
        if (this._writing) {
            const status = this._writing.error ? 'note_view.unsaved'
                : this._writing.busy || this._writing.dirty ? 'note_view.saving' : 'note_view.saved';
            return html`
                <span class="note-date" role="status">${this.t(status)}</span>
                <button type="button" class="pill-btn" @click=${() => this._finishWriting()}>
                    <platform-icon name="check" size="16"></platform-icon>
                    ${this.t('note_view.done')}
                </button>
            `;
        }
        return html`
            ${this._renderAttachmentsHeaderButton('view')}
            ${includeDesktopGraphToggle
                ? html`
                    <button
                        type="button"
                        class=${`round-btn desktop-graph-toggle ${panelGraph ? 'active' : ''}`}
                        title=${this.t('note_view.graph_inline_title')}
                        aria-expanded=${String(panelGraph)}
                        @click=${() => this.emit('overlay-panel-toggle', { panel: 'graph' })}
                    >
                        <platform-icon name="git-branch" size="20"></platform-icon>
                    </button>
                `
                : nothing}
            <button
                type="button"
                class="round-btn danger"
                title=${this.t('note_view.action_delete')}
                @click=${() => this.emit('delete-note')}
            >
                <platform-icon name="trash" size="20"></platform-icon>
            </button>
            <button type="button" class=${includeDesktopGraphToggle ? 'pill-btn' : 'round-btn'}
                title=${this.t('note_edit.details')} aria-label=${this.t('note_edit.details')}
                @click=${() => this.emit('edit-note')}>
                <platform-icon name="settings" size="18"></platform-icon>
                ${includeDesktopGraphToggle ? this.t('note_view.properties') : nothing}
            </button>
        `;
    }

    _teardownMobileToolbarPortRendering() {
        if (this._lastMobileToolbarPortHost !== null) {
            render(nothing, this._lastMobileToolbarPortHost);
            this._lastMobileToolbarPortHost = null;
        }
    }

    _renderActions(ported: boolean) {
        // Keep save status and Done visible when page-header collapses its actions.
        const mobileHost = !this._writing && this._mobile.matches && this.mobileHeaderActionsHost !== null;
        if (mobileHost !== ported || (this.mode !== 'edit' && !this.note)) return nothing;
        return html`
            <div class="header-actions">
                ${this.mode === 'edit' ? this._renderEditHeaderActionsContent() : this._renderViewHeaderActionsContent(!ported)}
            </div>
        `;
    }

    _syncMobileToolbarPort() {
        const host = this._mobile.matches ? this.mobileHeaderActionsHost : null;
        if (this._lastMobileToolbarPortHost !== host) this._teardownMobileToolbarPortRendering();
        if (host === null) return;
        render(this._renderActions(true), host);
        this._lastMobileToolbarPortHost = host;
    }

    _renderMarkdownFormatStatusBanner() {
        if (!this.markdownFormatting) {
            return nothing;
        }
        const mfProg = this.markdownFormatProgress;
        const progress = isPlainRecord(mfProg)
            && typeof mfProg.done === 'number'
            && typeof mfProg.total === 'number'
            && mfProg.total > 0
            ? {
                done: mfProg.done,
                total: mfProg.total,
                pct: Math.min(100, Math.round((mfProg.done / mfProg.total) * 100)),
            }
            : null;
        return html`
            <div class="note-markdown-format-banner" role="status" aria-live="polite">
                <platform-spinner size="sm"></platform-spinner>
                <div class="note-markdown-format-banner-main">
                    <div class="note-markdown-format-banner-head">
                        <span>${
                            progress !== null
                                ? this.t('note_view.markdown_format_progress', { done: progress.done, total: progress.total })
                                : this.t('note_view.markdown_formatting')
                        }</span>
                        ${progress !== null ? html`<span class="note-markdown-format-banner-pct">${progress.pct}%</span>` : ''}
                    </div>
                    ${renderProgress(this.t('note_view.markdown_formatting'), progress === null ? null : progress.pct)}
                </div>
            </div>
        `;
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this._syncMobileToolbarPort();
        if (this._draftId && !this._draftFinished && [...changed.keys()].some(field => String(field).startsWith('_edit'))) {
            clearTimeout(this._draftTimer);
            this._draftTimer = setTimeout(() => this._flushDraft(), 350);
        }
        if (changed.has('mode') && this.mode === 'edit' && this.note === null
            && !this._editDescription && window.matchMedia('(pointer: fine)').matches) {
            this.renderRoot.querySelector<HTMLTextAreaElement>('.title-input')?.focus({ preventScroll: true });
        }
    }

    override render(): TemplateResult {
        if (this.mode === 'edit') {
            return this._renderEdit();
        }
        if (!this.note || typeof this.note !== 'object') {
            throw new Error('NetworkleNoteCardView: .note is required for view mode');
        }
        return this._renderView();
    }

    _renderView() {
        const note = this.note;
        if (note === null) {
            throw new Error('NetworkleNoteCardView: .note is required for view mode');
        }
        const title = typeof note.name === 'string' && note.name.length > 0
            ? note.name
            : this.t('note_view.untitled');
        const description = typeof note.description === 'string' ? note.description : '';
        const dateText = this._formatNoteDate(
            note.note_date || note.updated_at || note.created_at,
        );
        const summaryText = this._summaryText();
        const summaryTime = this._summaryGeneratedAt();
        const summaryEntities = this._summaryEntities();
        const tasks = this._noteTasks();
        const panelGraph = this.mobileHeaderPanel === 'graph';
        const mobileFloatingPanel =
            this.mobileHeaderPanel === 'summary' || this.mobileHeaderPanel === 'neighbors';

        return html`
            <div class="layout">
                <section class="main">
                    <header class="header">
                        <div class="title-block">
                            ${this._writing ? this._renderTitleInput() : html`
                                <h1 class="title" tabindex="0"
                                    @click=${(e: MouseEvent) => this._beginWriting(e, true)}
                                    @keydown=${(e: KeyboardEvent) => this._onWritingKey(e, true)}
                                >${title}</h1>
                            `}
                            ${dateText
                                ? html`<span class="note-date">${this.t('note_view.date_prefix', { date: dateText })}</span>`
                                : ''}
                            ${this._renderViewNoteMetaRibbon()}
                        </div>
                        ${this._renderActions(false)}
                        ${mobileFloatingPanel
                            ? html`
                                <div class="mobile-header-panels">
                                    ${this._renderMobileHeaderPanel(summaryText, summaryTime, summaryEntities)}
                                </div>
                            `
                            : nothing}
                    </header>
                    ${this._writing?.error ? html`
                        <div class="form-error" role="alert">
                            ${this._writing.error}
                            <button type="button" class="retry-write" @click=${() => this._saveWriting()}>
                                ${this.t('note_view.retry')}
                            </button>
                        </div>` : nothing}
                    ${panelGraph ? nothing : this._renderMarkdownFormatStatusBanner()}
                    <div class="note-primary-pane">
                        ${panelGraph
                            ? this._renderNoteGraphInlineSection()
                            : this._writing ? this._renderWritingSurface()
                            : html`
                                <div class=${`note-text-scroll${this.markdownFormatting ? ' markdown-format-status-active' : ''}`}>
                                    <div class="note-text-body-wrap">
                                        ${description.length > 0
                                            ? html`
                                                <article
                                                    class="markdown" tabindex="0"
                                                    @keydown=${(e: KeyboardEvent) => this._onWritingKey(e, false)}
                                                    @click=${this._onMarkdownClick}
                                                    @mousemove=${this._onMarkdownMouseMove}
                                                    @mouseleave=${this._onMarkdownMouseLeave}
                                                >
                                                    ${unsafeHTML(renderMarkdownToHtml(description))}
                                                </article>
                                                <button
                                                    type="button"
                                                    class="note-markdown-format-btn"
                                                    title=${this.t('note_view.markdown_format_action')}
                                                    ?disabled=${this.markdownFormatting}
                                                    @click=${() => this.emit('format-markdown-request')}
                                                >
                                                    <svg
                                                        xmlns="http://www.w3.org/2000/svg"
                                                        width="20"
                                                        height="20"
                                                        viewBox="0 0 24 24"
                                                        fill="none"
                                                        stroke="currentColor"
                                                        stroke-width="2"
                                                        stroke-linecap="round"
                                                        stroke-linejoin="round"
                                                        aria-hidden="true"
                                                    >
                                                        <path d="M4 6h16" />
                                                        <path d="M7 12h10" />
                                                        <path d="M10 18h4" />
                                                        <path d="M4 18h3" />
                                                    </svg>
                                                </button>
                                            `
                                            : html`<button type="button" class="empty-text"
                                                @click=${(e: MouseEvent) => this._beginWriting(e, false)}
                                            >${this.t('note_view.no_description')}</button>`}
                                    </div>
                                </div>
                            `}
                    </div>
                </section>

                <aside class="sidebar">
                    ${this._renderSummaryCard(summaryText, summaryTime, summaryEntities)}
                    ${this._renderTasksCard(tasks)}
                    ${this._renderNeighborsSection()}
                </aside>
            </div>
            ${this._renderAttachmentInput()}
            <networkle-entity-hover-preview
                ?preview-open=${this._mentionPreviewOpen}
                .entityId=${this._mentionHoverEntityId}
                .anchorRect=${this._mentionHoverAnchorRect}
                @preview-enter=${this._onPreviewEnter}
                @preview-leave=${this._onPreviewLeave}
                @open=${this._onPreviewOpen}
            ></networkle-entity-hover-preview>
        `;
    }

    _renderSummaryCard(summaryText: string, summaryTime: string, summaryEntities: readonly string[]): unknown {
        const stage = typeof this.aiProgressStage === 'string' ? this.aiProgressStage : '';
        const status = typeof this.aiProgressStatus === 'string' ? this.aiProgressStatus : '';
        const progressPctRaw = typeof this.aiProgressPct === 'number' ? this.aiProgressPct : 0;
        const progressPct = Math.max(0, Math.min(100, progressPctRaw));
        const stageOrStatus = stage.length > 0
            ? stage
            : (status.length > 0 ? status : this.t('note_view.summary_progress_stage_fallback'));
        const relatedForLookup = this.card !== null && Array.isArray(this.card.related_entities)
            ? this.card.related_entities
            : [];
        const summaryLookup = buildSummaryEntityLookupFromRelated(relatedForLookup);
        const typeRows = this._entityTypeItems();
        const analysisErr = this._noteAnalysisErrorMessage();
        return html`
            <section class="card summary-card">
                <div class="card-header">
                    <h3 class="card-title">
                        <span class="summary-title-icon" aria-hidden="true"></span>
                        <span class="summary-title-text">${this.t('note_view.summary_title')}</span>
                    </h3>
                    <button
                        type="button"
                        class="round-btn"
                        title=${this.t('note_view.summary_refresh')}
                        ?disabled=${this.aiAnalyzing}
                        @click=${() => this.emit('refresh-summary')}
                        style="width: 36px; height: 36px;"
                    >
                        <span
                            class=${`summary-refresh-icon ${this.aiAnalyzing ? 'spinning' : ''}`}
                            aria-hidden="true"
                        ></span>
                    </button>
                </div>
                ${summaryTime
                    ? html`<p class="summary-meta">${this.t('note_view.summary_generated_at', { time: summaryTime })}</p>`
                    : ''}
                ${this.aiAnalyzing
                    ? html`<p class="summary-status analyzing">${this.aiStatusText}</p>`
                    : summaryText.length > 0
                    ? html`
                        <p class="summary-text">${summaryText}</p>
                        ${analysisErr.length > 0
                            ? html`
                                <div class="summary-analysis-error">
                                    <p class="summary-analysis-error-title">${this.t('note_view.summary_analysis_failed_title')}</p>
                                    <p class="summary-analysis-error-detail">${analysisErr}</p>
                                    <p class="summary-analysis-error-hint">${this.t('note_view.summary_analysis_retry_hint')}</p>
                                </div>`
                            : nothing}`
                    : analysisErr.length > 0
                    ? html`
                        <div class="summary-analysis-error">
                            <p class="summary-analysis-error-title">${this.t('note_view.summary_analysis_failed_title')}</p>
                            <p class="summary-analysis-error-detail">${analysisErr}</p>
                            <p class="summary-analysis-error-hint">${this.t('note_view.summary_analysis_retry_hint')}</p>
                        </div>`
                    : html`<p class="summary-text" style="color: var(--networkle-note-text-muted);">${this.t('note_view.no_summary')}</p>`}
                ${this.aiAnalyzing
                    ? html`
                        <div class="summary-progress">
                            <div class="summary-progress-head">
                                <span class="summary-progress-stage">${stageOrStatus}</span>
                                <span class="summary-progress-pct">${progressPct}%</span>
                            </div>
                            ${renderProgress(stageOrStatus, progressPct)}
                        </div>
                    `
                    : nothing}
                ${summaryEntities.length > 0 ? html`
                    <div class="summary-tags">
                        ${summaryEntities.map((tag, idx) => {
                            const tone = ['violet', 'yellow', 'orange'][idx % 3];
                            const resolved = resolveSummaryChipEntity(tag, summaryLookup);
                            const chipIcon = resolved
                                ? entityDisplayIconName(resolved, typeRows)
                                : summaryChipUnresolvedIconName();
                            if (resolved) {
                                return html`
                                    <button
                                        type="button"
                                        class="summary-tag summary-tag--clickable tag-${tone}"
                                        @click=${(e: MouseEvent) => {
                                            e.stopPropagation();
                                            this._emitEntityOpen(resolved.entity_id);
                                        }}
                                    >
                                        <platform-icon name=${chipIcon} size="12"></platform-icon>${tag}
                                    </button>
                                `;
                            }
                            return html`
                                <span class="summary-tag tag-${tone}">
                                    <platform-icon name=${chipIcon} size="12"></platform-icon>${tag}
                                </span>
                            `;
                        })}
                    </div>
                ` : ''}
            </section>
        `;
    }

    _renderTasksCard(tasks: Record<string, unknown>[]): unknown {
        const busy = this._entities.createInFlight || this._relationships.createInFlight;
        const retry = this._unlinkedTask?.text === this._taskText.trim();
        const noteId = this.note?.entity_id;
        const edges = tasks.length && typeof noteId === 'string'
            ? extractNeighborEdges(this.card, noteId, { skipTaskNeighbors: false }) : [];
        return html`
            <section class="card tasks-card">
                <h3 class="card-title">${this.t('note_view.tasks_title')}</h3>
                <div class="tasks-list">
                    ${tasks.length === 0 && !retry
                        ? html`<p class="related-empty">${this.t('note_view.no_tasks')}</p>`
                        : tasks.map((task) => {
                            const entityId = task.entity_id;
                            if (typeof entityId !== 'string' || entityId.length === 0) {
                                throw new Error('NetworkleNoteCardView: task entity_id required');
                            }
                            const name = task.name;
                            const text = typeof name === 'string' && name.length > 0 ? name : entityId;
                            const edge = edges.find(({ otherId, rel }) => otherId === entityId && rel.relationship_type === 'related_to');
                            const linkId = edge?.rel.relationship_id;
                            const workItemId = typeof task.work_item_id === 'string' ? task.work_item_id.trim() : '';
                            return html`
                                <div class="task-row">
                                    <button
                                        type="button"
                                        class="task-text"
                                        @click=${() => workItemId ? openLinkedTask(this, workItemId) : this._emitEntityOpen(entityId)}
                                    >${text}</button>
                                    ${workItemId ? html`
                                        <platform-button variant="ghost" icon-only
                                            aria-label=${this.t('note_view.task_entity', { name: text })}
                                            title=${this.t('note_view.task_entity', { name: text })}
                                            @click=${() => this._emitEntityOpen(entityId)}>
                                            <platform-icon name="git-branch" size="16"></platform-icon>
                                        </platform-button>
                                    ` : nothing}
                                    ${typeof linkId === 'string' ? html`
                                        <platform-button variant="ghost" icon-only class="task-unlink"
                                            aria-label=${this.t('note_view.task_unlink', { name: text })}
                                            title=${this.t('note_view.task_unlink', { name: text })}
                                            ?loading=${this._relationships.isBusy(linkId)}
                                            @click=${() => this._unlinkTask(linkId)}>
                                            <platform-icon name="close" size="16"></platform-icon>
                                        </platform-button>
                                    ` : nothing}
                                </div>
                            `;
                        })}
                </div>
                <div class="task-add-input">
                    <input type="text" data-canon="composer" enterkeyhint="send"
                        aria-label=${this.t('note_view.task_add_placeholder')}
                        placeholder=${this.t('note_view.task_add_placeholder')}
                        .value=${this._taskText} ?readonly=${busy}
                        @input=${(e: InputEvent) => {
                            if (e.target instanceof HTMLInputElement) this._taskText = e.target.value;
                        }}
                        @keydown=${(e: KeyboardEvent) => {
                            if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.repeat) return;
                            e.preventDefault();
                            void this._addTask();
                        }}
                    />
                    <platform-button variant="ghost" ?icon-only=${!retry} class="task-submit" ?loading=${busy}
                        ?disabled=${!this._taskText.trim()}
                        aria-label=${this.t(retry ? 'note_view.retry' : 'note_view.task_add_placeholder')}
                        @click=${this._addTask}>
                        ${retry ? this.t('note_view.retry') : html`<platform-icon name="plus" size="18"></platform-icon>`}
                    </platform-button>
                </div>
                ${retry && !busy ? html`<div role="alert" class="task-retry">${this.t('note_view.task_retry')}</div>` : nothing}
            </section>
        `;
    }

    _renderAttachmentInput() {
        return html`
            ${renderFileInput({
                id: this._attachmentInputId,
                dataRole: 'note-attachment-input',
                multiple: true,
                onChange: this._onUploadFiles,
            })}
        `;
    }

    _renderTitleInput() {
        return html`
            <textarea
                class="title-input"
                rows="1"
                enterkeyhint="next"
                data-canon="inline-edit"
                aria-label=${this.t('note_edit.placeholder_title')}
                placeholder=${this.t('note_edit.placeholder_title')}
                .value=${this._editName}
                @input=${this._onNameInput}
            ></textarea>
        `;
    }

    _renderWritingSurface() {
        return html`
            <div class="description-edit-wrap">
                <platform-markdown-editor
                    class="description-md-editor"
                    variant="embed"
                    prose
                    .label=${this.t('note_edit.field_description')}
                    .value=${this._editDescription}
                    .placeholder=${this.t('note_edit.placeholder_description')}
                    .enableMentions=${true}
                    .showHeader=${false}
                    .showHint=${false}
                    .showPreview=${false}
                    .showFormatToolbar=${true}
                    .minHeight=${220}
                    @change=${(e: CustomEvent) => this._onDescriptionChange(e)}
                    @mention-query=${(e: CustomEvent) => this._onDescriptionMentionQuery(e)}
                ></platform-markdown-editor>
                ${this._mentionOpen ? this._renderMentionPopover() : ''}
            </div>
        `;
    }

    _renderEdit() {
        return html`
            <div class="layout edit-mode" ?inert=${this._savePending()}>
                <section class="main">
                    <header class="header">
                        <div class="edit-date">
                            <platform-icon name="calendar" size="16"></platform-icon>
                            ${this._formatNoteDate(this._editDate || calendarToday().toString())}
                        </div>
                        <div class="title-block">
                            ${this._renderTitleInput()}
                        </div>
                        ${this._renderActions(false)}
                    </header>

                    ${this._formError.length > 0
                        ? html`<div class="form-error" role="alert">${this._formError}</div>`
                        : nothing}
                    ${this._renderWritingSurface()}
                    <footer class="editor-footer">
                        <span role="status">${this._draftStatus === 'failed' ? this.t('note_edit.draft_unavailable')
                            : this._draftStatus === 'restored' ? this.t('note_edit.draft_restored')
                            : this._draftStatus === 'saved' ? this.t('note_edit.draft_saved')
                            : this.t('note_edit.mention_hint')}</span>
                        <kbd>Ctrl / ⌘ + Enter</kbd>
                    </footer>
                    ${this._renderAttachmentInput()}
                </section>
                <details class="note-properties" ?open=${!this._mobile.matches}>
                    <summary>
                        <platform-icon name="calendar" size="18"></platform-icon>
                        ${this.t('note_edit.details')}
                    </summary>
                    <div class="edit-row">
                        <platform-field
                            type="date"
                            mode="edit"
                            .label=${this.t('note_edit.field_date')}
                            .value=${this._editDate.length > 0 ? this._editDate : null}
                            @change=${this._onEditDateChange}
                        ></platform-field>
                        <platform-field
                            type="array"
                            mode="edit"
                            .label=${this.t('note_edit.field_tags')}
                            .placeholder=${this.t('note_edit.placeholder_tag')}
                            .config=${{ preserve_case: true }}
                            .value=${this._editTags}
                            @change=${this._onTagsChange}
                        ></platform-field>
                    </div>

                    ${this._renderEditNoteSemantics()}
                </details>
            </div>
        `;
    }
}

customElements.define('networkle-note-card-view', NetworkleNoteCardView);
