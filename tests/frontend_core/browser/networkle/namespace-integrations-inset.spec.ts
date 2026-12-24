/**
 * Интеграции пространства не добавляют второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { headerTitle, inset } from '../helpers/page-header.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import {
    namespaceIntegrationsListOp,
    namespaceIntegrationAuthorizeOp,
    namespaceIntegrationEntitiesSyncOp,
    namespaceIntegrationAutoSyncOp,
    namespaceIntegrationAutoNoteAiOp,
    namespaceIntegrationCustomFieldsSyncOp,
} from '../../../../apps/networkle/ui/events/resources/namespace-integrations.resource.js';
import { taskGetOp } from '../../../../apps/networkle/ui/events/resources/tasks.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/namespace-integrations-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-namespace-integrations-inset.png';
const TITLE = 'Integrations';
const NAMESPACE = 'docs';
const realRequest = platformWs.request;

describe('networkle namespace integrations inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/namespace_integrations/list_requested') {
                return Promise.resolve({ items: [] });
            }
            return Promise.resolve({});
        };
        await bootstrapLocalizedTestBus('networkle', {
            factories: [
                namespacesResource,
                namespaceIntegrationsListOp,
                namespaceIntegrationAuthorizeOp,
                namespaceIntegrationEntitiesSyncOp,
                namespaceIntegrationAutoSyncOp,
                namespaceIntegrationAutoNoteAiOp,
                namespaceIntegrationCustomFieldsSyncOp,
                taskGetOp,
            ],
        }, 'en');
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('интеграции начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:420px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="integrations-island" style="display:block;width:640px;height:580px;">
                    <networkle-namespace-integrations-page .itemId=${NAMESPACE} style="display:block;height:100%;"></networkle-namespace-integrations-page>
                </platform-island>
            </div>
        `);
        getPlatformBus().dispatch(
            'networkle/namespaces/list_loaded',
            { items: [{ name: NAMESPACE, description: '' }], total: 1 },
            { source: 'system' },
        );
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('networkle-namespace-integrations-page')?.textContent === TITLE
                && (document.querySelector('networkle-namespace-integrations-page')?.shadowRoot?.textContent?.includes('AmoCRM') ?? false),
            'integrations ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const integrations = headerTitle('networkle-namespace-integrations-page');
        if (reference === null || integrations === null) throw new Error('titles required');
        expect(inset(integrations, '#integrations-island')).to.equal(inset(reference, '#ref'));
        expect(inset(integrations, '#integrations-island')).to.be.greaterThan(0);

        const page = document.querySelector('networkle-namespace-integrations-page');
        if (!(page instanceof HTMLElement) || page.shadowRoot === null) throw new Error('page required');
        const headerWrap = page.shadowRoot.querySelector('.header-wrap');
        const scroll = page.shadowRoot.querySelector('.scroll');
        if (!(headerWrap instanceof HTMLElement) || !(scroll instanceof HTMLElement)) throw new Error('layout required');
        expect(getComputedStyle(headerWrap).paddingLeft).to.equal('0px');
        expect(getComputedStyle(scroll).paddingLeft).to.equal('0px');

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
