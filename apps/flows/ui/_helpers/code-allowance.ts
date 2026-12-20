import type { OpController } from '@platform/lib/base/use-resource.js';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { codeExecuteOp, codeValidateOp } from '../events/resources/code.resource.js';
import { flowsCodeAgentRebuildOp } from '../events/resources/code-agent.resource.js';

export function watchCodeAllowance(host: PlatformElement, allowance: OpController): void {
    const refresh = () => { void allowance.run(); };
    for (const op of [codeExecuteOp, codeValidateOp, flowsCodeAgentRebuildOp]) {
        host.useEvent(op.events.SUCCEEDED, refresh);
        host.useEvent(op.events.FAILED, refresh);
    }
    refresh();
}
