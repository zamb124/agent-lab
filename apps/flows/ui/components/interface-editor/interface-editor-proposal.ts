import { inlineTextProperty } from '@platform/lib/flow-ui/editor/inline-text-edit.js';
import type { ConfirmChange } from '@platform/lib/components/platform-confirm-modal.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import {
    containerBlocks, documentProblems, findPage, frozenStateFields, insertBlock, insertPage,
    isFlowUiBlock, isFlowUiPage, locateBlock, moveBlock, removeBlock, removePage, replaceBlock,
    setPageProperty, walkPage, type CatalogEntry, type FlowUiBlock, type FlowUiDocument,
} from '../../_helpers/interface-editor-domain.js';
import { stableStringify } from './interface-editor-drafts.js';

function id(value: unknown): string {
    if (typeof value !== 'string' || !value) throw new Error('interface editor: missing target id');
    return value;
}

function describe(value: unknown): string {
    return JSON.stringify(value, null, 2);
}

/** Compose against a private candidate. Labels and values come from the commands, never model prose. */
export function interfaceProposal(
    source: FlowUiDocument, changes: unknown, catalog: readonly CatalogEntry[], schema: unknown,
    t: (key: string) => string,
) {
    if (!Array.isArray(changes) || !changes.length) throw new Error('Invalid interface changes');
    let document = source;
    let pageId = source.start_page_id;
    let blockId = '';
    const review: ConfirmChange[] = [];
    const blockText = (block: FlowUiBlock) => {
        const key = inlineTextProperty(block.type);
        const text = key && block[key];
        return typeof text === 'string' && text ? text : block.block_id;
    };
    const blockLabel = (block: FlowUiBlock) => `${t('interface_editor.block_' + block.type)} · ${blockText(block)}`;
    const pageLabels = new Map([['title', 'page_title'], ['page_id', 'prop_page_id'],
        ['show_title', 'page_show_title'], ['show_in_navigation', 'page_navigation']]);
    for (const item of changes) {
        if (!isPlainRecord(item)) throw new Error('Invalid interface change');
        const { op, page, block } = item;
        blockId = '';
        if (op === 'create_page' && isFlowUiPage(page)) {
            document = insertPage(document, page);
            pageId = page.page_id;
            review.push({ label: `${t('interface_editor.page_add')} · ${page.title || pageId}`,
                description: walkPage(page).map(entry => blockLabel(entry.block)).join('\n'), after: describe(page) });
            continue;
        }
        pageId = id(item.page_id);
        const current = findPage(document, pageId);
        const target = current.title ? `${current.title} (${pageId})` : pageId;
        if (op === 'edit_page' && isPlainRecord(page)) {
            const resultPageId = id(page.page_id);
            const before: Record<string, unknown> = {};
            const after: Record<string, unknown> = {};
            for (const key of ['title', 'show_title', 'show_in_navigation', 'blocks', 'page_id']) {
                if (!Object.hasOwn(page, key) || stableStringify(current[key]) === stableStringify(page[key])) continue;
                before[key] = current[key];
                after[key] = page[key];
                document = setPageProperty(document, pageId, key, page[key]);
            }
            pageId = resultPageId;
            const description = Object.keys(after).map(key => {
                const label = pageLabels.get(key);
                return label ? `${t(`interface_editor.${label}`)} · ${before[key] ?? '—'} → ${after[key]}` : '';
            }).filter(Boolean).join('\n');
            if (Object.keys(after).length) review.push({ label: `${t('interface_editor.review_edit_page')} · ${target}`,
                description, before: describe(before), after: describe(after) });
        } else if (op === 'remove_page') {
            document = removePage(document, pageId);
            pageId = document.start_page_id;
            review.push({ label: `${t('interface_editor.page_remove')} · ${target}`, before: describe(current) });
        } else if (op === 'set_start_page') {
            document = { ...document, start_page_id: pageId };
        } else if (op === 'insert_block' || op === 'move_block') {
            const container = id(item.container);
            const length = containerBlocks(current, container).length;
            const index = item.index === null ? length : item.index;
            if (typeof index !== 'number' || !Number.isInteger(index) || index < 0 || index > length) {
                throw new Error('Invalid insertion index');
            }
            if (op === 'insert_block' && isFlowUiBlock(block)) {
                document = insertBlock(document, pageId, container, index, block);
                blockId = block.block_id;
                review.push({ label: `${t('interface_editor.review_insert_block')} · ${target} / ${t('interface_editor.block_' + block.type)} · ${blockId}`,
                    description: blockText(block), after: describe({ container, index, block }) });
            } else if (op === 'move_block') {
                blockId = id(item.block_id);
                const from = locateBlock(current, blockId);
                document = moveBlock(document, pageId, blockId, container, index);
                const to = locateBlock(findPage(document, pageId), blockId);
                review.push({ label: `${t('interface_editor.review_move_block')} · ${target} / ${blockId}`,
                    before: `${from.containerKey} [${from.index}]`, after: `${to.containerKey} [${to.index}]` });
            } else throw new Error('Invalid block');
        } else {
            const targetBlockId = id(item.block_id);
            const prior = locateBlock(current, targetBlockId).block;
            const label = `${target} / ${t('interface_editor.block_' + prior.type)} · ${targetBlockId}`;
            if (op === 'remove_block') {
                document = removeBlock(document, pageId, targetBlockId);
                review.push({ label: `${t('interface_editor.review_remove_block')} · ${label}`, description: blockText(prior), before: describe(prior) });
            } else if (op === 'replace_block' && isFlowUiBlock(block)) {
                document = replaceBlock(document, pageId, targetBlockId, block);
                blockId = block.block_id;
                review.push({ label: `${t('interface_editor.review_replace_block')} · ${label}`, description: blockText(prior) !== blockText(block) ? `${blockText(prior)} → ${blockText(block)}` : '',
                    before: describe(prior), after: describe(block) });
            } else throw new Error('Invalid interface operation');
        }
    }
    if (document.start_page_id !== source.start_page_id) {
        review.push({ label: t('interface_editor.page_start'), before: source.start_page_id, after: document.start_page_id });
    }
    if (stableStringify(document) === stableStringify(source)) throw new Error('No changes to the interface');
    const pages = isPlainRecord(schema) && isPlainRecord(schema.properties) ? schema.properties.pages : null;
    if (!isPlainRecord(pages) || typeof pages.maxItems !== 'number') throw new Error('Missing schema page limit');
    if (document.pages.length > pages.maxItems) throw new Error('Too many pages');
    const errors = documentProblems(document, catalog, frozenStateFields(schema)).filter(p => p.severity === 'error');
    if (errors.length) throw new Error(JSON.stringify(errors.slice(0, 5)));
    return { document, pageId, blockId, review };
}
