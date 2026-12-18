import { html } from 'lit';
import { fixture, fixtureCleanup, expect, aTimeout, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { qs, shadow } from '../helpers/dom.js';
import { CoreEvents, platformWs, WsTransportError } from '@platform/lib/events/index.js';
import { FlowEditorPage } from '../../../../apps/flows/ui/pages/flow-editor-page.js';
import { codeEditorStateOp } from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { interfaceEditorSlice } from '../../../../apps/flows/ui/events/resources/interface-editor.resource.js';
import { dataflowInspectOp } from '../../../../apps/flows/ui/events/resources/dataflow.resource.js';
import {
    flowsResource, flowUpdateOp, branchRemoveOp, flowReloadFromBundleOp,
} from '../../../../apps/flows/ui/events/resources/flows.resource.js';

class InspectPage extends FlowEditorPage {
    override _renderWorkspaceShell() { return html``; }
}
customElements.define('test-inspect-page', InspectPage);

describe('flow editor dataflow recovery', () => {
    const originalRequest = platformWs.request;
    afterEach(() => {
        fixtureCleanup();
        platformWs.request = originalRequest;
        resetPlatformState();
    });

    for (const retry of ['click', 'reconnect']) {
        it(`reports a failed inspect once and recovers on ${retry}`, async () => {
            resetPlatformState();
            const bus = bootstrapTestBus({ factories: [
                flowsResource, flowUpdateOp, branchRemoveOp, flowReloadFromBundleOp, editorResource,
                codeEditorStateOp, dataflowInspectOp, interfaceEditorSlice,
            ] });
            bus.dispatch('flows/editor/flow_loaded', {
                flow: { flow_id: 'demo', name: 'Demo', nodes: {}, edges: [], entry: null,
                    variables: {}, resources: {}, triggers: {}, branches: {} },
                branchId: 'base', previewExecutionState: null,
            });
            let requests = 0;
            platformWs.request = async opts => {
                if (opts.type !== dataflowInspectOp.commandType) throw new Error(opts.type);
                if (++requests === 1) throw new WsTransportError('Offline', 'ws_disconnected');
                return { nodes: {} };
            };
            const page = await fixture<InspectPage>(html`<test-inspect-page flow-id="demo"></test-inspect-page>`);
            await waitUntil(() => shadow(page).querySelector('[role="alert"]') !== null);
            expect(qs(shadow(page), '[role="alert"]').textContent).to.include('Offline');
            page.requestUpdate();
            await aTimeout(350);
            expect(requests).to.equal(1);
            if (retry === 'click') qs(shadow(page), '[role="alert"] platform-button').click();
            else bus.dispatch(CoreEvents.WS_CONNECTED, { url: 'ws://localhost' });
            await waitUntil(() => editorResource.selectors.slice(bus.getState()).dataflow !== null);
            expect(requests).to.equal(2);
            expect(shadow(page).querySelector('[role="alert"]')).to.equal(null);
        });
    }
});
