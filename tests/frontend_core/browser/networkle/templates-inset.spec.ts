/**
 * Шаблоны NETWORKLE не добавляют второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { headerTitle, inset } from '../helpers/page-header.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import {
    templatesResource,
    templateUpdateOp,
    templateSchemaOptionsOp,
    templateTypeUpsertOp,
    templateTypeDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/templates.resource.js';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/templates-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-templates-inset.png';
const TITLE = 'Namespace templates';
const realRequest = platformWs.request;

describe('networkle templates inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        platformWs.request = (opts) => {
            if (opts.type.endsWith('list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/templates/schema_options_requested') {
                return Promise.resolve({});
            }
            return Promise.resolve({});
        };
        await bootstrapLocalizedTestBus('networkle', {
            factories: [
                templatesResource,
                namespacesResource,
                templateUpdateOp,
                templateSchemaOptionsOp,
                templateTypeUpsertOp,
                templateTypeDeleteOp,
            ],
        }, 'en');
        await ensureTokensLoaded();
        await setViewport({ width: 1600, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('шаблоны начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:420px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="templates-island" style="display:block;width:980px;height:420px;">
                    <networkle-templates-page style="display:block;height:100%;"></networkle-templates-page>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('networkle-templates-page')?.textContent === TITLE
                && document.querySelector('networkle-templates-page')?.shadowRoot?.querySelector('platform-empty-state')?.getAttribute('title') === 'No templates yet',
            'templates ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const templates = headerTitle('networkle-templates-page');
        if (reference === null || templates === null) throw new Error('titles required');
        expect(inset(templates, '#templates-island')).to.equal(inset(reference, '#ref'));
        expect(inset(templates, '#templates-island')).to.be.greaterThan(0);

        const page = document.querySelector('networkle-templates-page');
        if (!(page instanceof HTMLElement) || page.shadowRoot === null) throw new Error('page required');
        const scroll = page.shadowRoot.querySelector('.scroll');
        const crumbs = page.shadowRoot.querySelector('page-header')?.shadowRoot?.querySelector('platform-breadcrumbs');
        if (!(scroll instanceof HTMLElement) || !(crumbs instanceof HTMLElement)) throw new Error('layout required');
        expect(getComputedStyle(scroll).paddingLeft).to.equal('0px');
        expect(getComputedStyle(crumbs).paddingLeft).to.equal('0px');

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
