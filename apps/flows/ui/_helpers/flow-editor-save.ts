import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { buildFlowPublishBody } from './flows-resolvers.js';

type Editor = Pick<ControllerFor<'flows/editor'>, 'state' | 'setSaving' | 'confirmPublish'>;
type Publish = Pick<ControllerFor<'flows/flow_update'>, 'run' | 'busy'>;

/** Only this request can acknowledge its snapshot. Other dialogs also use flow_update. */
export async function saveEditorFlow(editor: Editor, update: Publish, flowId: string): Promise<boolean> {
    const state = editor.state;
    if (state.isSaving || update.busy || state.flowId !== flowId) return false;
    const body = buildFlowPublishBody(state);
    if (!body) return false;
    editor.setSaving({ saving: true });
    try {
        const result = await update.run({ ...body, flow_id: flowId });
        if (result === null) return false;
        if (!isPlainRecord(result) || result.flow_id !== flowId || typeof result.version !== 'string' || !result.version) {
            throw new Error('flows/editor: updated flow and version required');
        }
        const current = editor.state;
        if (current.flowId !== flowId || current.currentBranchId !== state.currentBranchId) return false;
        editor.confirmPublish({
            flowId,
            branchId: state.currentBranchId,
            version: result.version,
            dirty: current.branchData !== state.branchData || current.flowConfig !== state.flowConfig,
        });
        return true;
    } finally {
        editor.setSaving({ saving: false });
    }
}
