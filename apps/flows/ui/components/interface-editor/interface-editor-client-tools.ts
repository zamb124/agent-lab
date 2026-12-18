import { randomUuid } from '@platform/lib/a2a/a2a-codec.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { blockCatalog, catalogEntry, findPage, type EditorHistory } from '../../_helpers/interface-editor-domain.js';
import { browserEditorTools } from '../editor/flows-editor-client-tools.js';
import { commitInterfaceDraft, readDraft, stableStringify } from './interface-editor-drafts.js';
import { interfaceProposal } from './interface-editor-proposal.js';

const READ = 'flows_editor_read_interface';
const PROPOSE = 'flows_editor_propose_interface';

interface InterfaceScope {
    key: string;
    flowId: string;
    branchId: string;
    pageId: string;
    blockId: string;
    history: EditorHistory;
    schema: unknown;
}

export function createInterfaceClientTools(
    ui: ControllerFor<'flows/interface_editor'>,
    current: () => InterfaceScope | null,
    t: (key: string) => string,
) {
    // History objects are immutable and replaced even on undo. Never retain a past document.
    const revisions = new WeakMap<EditorHistory, {
        token: string; taskId: string; key: string; pageId: string; blockId: string;
    }>();
    const active = () => {
        const scope = current();
        return scope?.schema && !ui.value.preview && ui.value.documentKey === scope.key ? scope : null;
    };
    return browserEditorTools(() => active() ? [READ, PROPOSE] : [], async (call, taskId, signal) => {
        const scope = active();
        const args = call.arguments;
        if (!scope || !taskId || args?.flow_id !== scope.flowId || args.branch_id !== scope.branchId) {
            throw new Error('Open the requested flow and branch in the interface editor');
        }
        const { history, schema, key, pageId, blockId } = scope;
        const document = history.present;
        const catalog = blockCatalog(schema);
        const tool_call_id = call.tool_call_id;
        const revision = revisions.get(history);
        const matches = revision && revision.taskId === taskId && revision.key === key
            && revision.pageId === pageId && revision.blockId === blockId;
        if (call.name === READ) {
            const requested = args.page_id ?? pageId;
            if (typeof requested !== 'string' || !Array.isArray(args.block_types)) throw new Error('Invalid interface read');
            const page = findPage(document, requested);
            const properties = args.block_types.map(type => {
                if (typeof type !== 'string') throw new Error('Invalid block type');
                return { type, properties: catalogEntry(catalog, type).properties };
            });
            const token = matches ? revision.token : randomUuid();
            revisions.set(history, { token, taskId, key, pageId, blockId });
            return { tool_call_id, outcome: 'ok', output: JSON.stringify({
                revision: token, active_page_id: pageId, selected_block_id: blockId, start_page_id: document.start_page_id,
                pages: document.pages.map(({ page_id, title }) => ({ page_id, title })), page,
                block_types: catalog.map(entry => entry.type), properties,
            }) };
        }
        if (!matches || args.revision !== revision.token) throw new Error('Stale draft or selection. Read the interface again.');
        const proposal = interfaceProposal(document, args.changes, catalog, schema, t);
        const draft = readDraft(key);
        const stored = stableStringify(draft);
        if (draft !== null && stored !== stableStringify(document)) {
            throw new Error('Another tab changed this draft. Reopen it before proposing changes.');
        }
        revisions.delete(history);
        const confirmed = await platformConfirm(t('interface_editor.review_hint'), {
            title: t('interface_editor.review_title'), subtitle: `${scope.flowId} · ${scope.branchId}`,
            variant: 'info', confirmText: t('interface_editor.review_apply'), cancelText: t('interface_editor.review_reject'),
            changes: proposal.review, signal,
        });
        if (signal.aborted) return { tool_call_id, outcome: 'cancelled', output: '' };
        if (confirmed !== true) return { tool_call_id, outcome: 'rejected', output: '' };
        const latest = active();
        if (!latest || latest.key !== key || latest.history !== history || latest.pageId !== pageId
            || latest.blockId !== blockId || stored !== stableStringify(readDraft(key))) {
            throw new Error('Interface changed during review. Nothing applied. Read the interface again.');
        }
        commitInterfaceDraft(ui, key, proposal.document);
        ui.selectPage({ pageId: proposal.pageId });
        if (proposal.blockId) ui.selectBlock({ blockId: proposal.blockId });
        return { tool_call_id, outcome: 'ok', output: JSON.stringify({
            status: 'applied_to_draft', page_id: proposal.pageId, selected_block_id: proposal.blockId,
        }) };
    });
}
