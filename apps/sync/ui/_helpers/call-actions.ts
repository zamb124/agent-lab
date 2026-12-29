import type { ControllerFor, OpController } from '@platform/lib/base/use-resource.js';

/** Returning to a minimized conversation must not issue a second accept. */
export function joinCall(ui: ControllerFor<'sync/call_ui'>, accept: OpController, callId: string) {
    if (!callId) return;
    if (ui.value.activeCall?.call_id === callId) {
        ui.expandOverlay(null);
        return;
    }
    if (!accept.busy) return accept.run({call_id: callId});
}
