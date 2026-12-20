/**
 * Smoke: embed-code-modal — секции snippet, token how-to, origins, backend/client examples.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories } from '@platform/lib/events/factories/register.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { embedCodeLoadOp } from '../../../../apps/frontend/ui/events/resources/embed.resource.js';
import '../../../../apps/frontend/ui/modals/embed-code-modal.js';
import {q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

const EMBED_ID = 'embed_modal_test';

const CODE_ENTRY = {
    embed_id: EMBED_ID,
    html_code: '<script type="module" src="https://cdn.linnex.io/lib/embed-flow-ui/flow-ui-embed-autoload.js"></script>',
    script_url: 'https://cdn.linnex.io/lib/embed-flow-ui/flow-ui-embed-autoload.js',
    token_endpoint: 'https://api.linnex.io/frontend/api/embed/configs/embed_modal_test/session-token',
    backend_proxy_code: 'async def issue_embed_session_token(...):',
    browser_to_host_backend_code: "await fetch('/api/flow-ui-token', { method: 'POST' })",
    allowed_origins: ['https://customer.example'],
};

describe('frontend-embed-code-modal', () => {
    beforeEach(() => {
        resetPlatformState();
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('при ошибке вместо бесконечной загрузки позволяет повторить запрос', async () => {
        registerFactory(embedCodeLoadOp);
        const collected = collectFactories([embedCodeLoadOp]);
        const bus = bootstrapTestBus({ slices: collected.slices, effects: [] });
        const el = await fixture<TestEl>(html`
            <frontend-embed-code-modal open .embedId=${EMBED_ID}></frontend-embed-code-modal>
        `);
        const root = shadow(el);
        const requestId = embedCodeLoadOp.selectors.slice(bus.getState()).lastRequestId;
        if (!requestId) throw new Error('Missing widget request');
        bus.dispatch('frontend/embed_code/failed', { message: 'Offline' }, { causation_id: requestId });
        await elementUpdated(el);
        qs(root, 'platform-empty-state[icon="alert-circle"] platform-button').click();
        await elementUpdated(el);
        expect(q(root, 'platform-empty-state[loading]')).not.to.equal(null);
        bus.dispatch('frontend/embed_code/succeeded', { result: CODE_ENTRY });
        await elementUpdated(el);
        expect(qs(root, 'pre').textContent).to.include('flow-ui-embed-autoload.js');
    });

    it('рендерит 5 секций с snippet, token how-to, origins и reference client example', async () => {
        registerFactory(embedCodeLoadOp);
        const collected = collectFactories([embedCodeLoadOp]);
        const bus = bootstrapTestBus({ slices: collected.slices, effects: [] });

        const el = await fixture<TestEl>(html`
            <frontend-embed-code-modal .embedId=${EMBED_ID}></frontend-embed-code-modal>
        `);
        await elementUpdated(el);

        el.open = true;
        await elementUpdated(el);
        bus.dispatch('frontend/embed_code/succeeded', { result: CODE_ENTRY });
        await elementUpdated(el);

        const root = shadow(el);
        const sections = qsa(root, '.section');
        function section(index: number) {
            const el = sections[index];
            if (!el) throw new Error(`Missing section ${index}`);
            return el;
        }
        expect(sections.length).to.equal(5);

        const htmlPre = qs(section(0), 'pre');
        expect(htmlPre.textContent).to.include('flow-ui-embed-autoload.js');

        expect(section(1).textContent).to.include('/session-token');
        expect(qsa(section(1), 'li').length).to.equal(3);

        expect(section(2).textContent).to.include('https://customer.example');

        expect(qs(section(3), 'pre').textContent).to.include('issue_embed_session_token');

        const clientSection = section(4);
        const clientDesc = q(clientSection, '.section-desc');
        expect(clientDesc).to.not.equal(null);
        expect(clientDesc?.textContent).to.match(/data-token-url|client_backend_example_description/);
        expect(qs(clientSection, 'pre').textContent).to.include("/api/flow-ui-token");

        const buttons = qsa(root, 'platform-button.copy-btn[icon=copy][icon-only]');
        expect(buttons).to.have.length(4);
        for (const button of buttons) expect(button.getAttribute('aria-label')).to.be.ok;
    });
});
