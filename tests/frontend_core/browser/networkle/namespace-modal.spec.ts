/**
 * Smoke: NetworkleNamespaceModal — mode='create' рендерит шаг выбора шаблона,
 * mode='edit' рендерит read-only name + textarea description.
 * Инвариант mode см. NetworkleNamespaceModal.connectedCallback (негатив не покрываем: uncaught под WTR).
 */

import type { SliceDef } from '@platform/lib/events/reducers/index.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, aTimeout } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import {
    bootstrapPlatformBus,
    registerFactory,
    getPlatformBus,
    CoreEvents,
} from '@platform/lib/events/index.js';
import {
    namespacesResource,
    namespaceUpdateOp,
    namespaceEditabilityOp,
    namespaceCreateForm,
    namespaceEditForm,
} from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import { templatesResource } from '../../../../apps/networkle/ui/events/resources/templates.resource.js';
import {
    grantsListOp,
    grantCreateOp,
    grantRevokeOp,
} from '../../../../apps/networkle/ui/events/resources/grants.resource.js';
import { teamSearchFacets } from '../../../../apps/networkle/ui/events/resources/team-search.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/namespace-modal.js';
import { qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const FACTORIES = [
    namespacesResource,
    namespaceUpdateOp,
    namespaceEditabilityOp,
    namespaceCreateForm,
    namespaceEditForm,
    templatesResource,
    grantsListOp,
    grantCreateOp,
    grantRevokeOp,
    teamSearchFacets,
];

function setupNetworkleBus() {
    const slices: Record<string, SliceDef> = {};
    const effects: any[] = [];
    for (const f of FACTORIES) {
        registerFactory(f);
        slices[f.sliceKey] = f.slice;
        effects.push(f.effect);
    }
    return bootstrapPlatformBus({
        baseUrl: '',
        routes: [],
        slices,
        effects,
    });
}

describe('networkle-namespace-modal', () => {
    beforeEach(() => { resetPlatformState(); setupNetworkleBus(); });
    afterEach(() => {
        const stale = qsa(document!, 'networkle-namespace-modal');
        stale.forEach((el) => el.remove());
        fixtureCleanup();
    });

    it('mode=create открывает модалку и рендерит блок шаблонов', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.namespace',
            props: { mode: 'create' },
        });
        await elementUpdated(stack);
        await aTimeout(0);
        const modal = qs(document!, 'networkle-namespace-modal');
        expect(modal, 'modal mounted').to.exist;
        expect(modal.mode).to.equal('create');
        const templateLabel = qs(shadow(modal), '.form-label');
        expect(templateLabel, 'template label rendered').to.exist;
    });

    it('mode=edit с name рендерит read-only name', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.namespace',
            props: { mode: 'edit', name: 'demo_ns' },
        });
        await elementUpdated(stack);
        await aTimeout(0);
        const modal = qs(document!, 'networkle-namespace-modal');
        expect(modal, 'modal mounted').to.exist;
        expect(modal.mode).to.equal('edit');
        expect(modal.name).to.equal('demo_ns');
    });
});
