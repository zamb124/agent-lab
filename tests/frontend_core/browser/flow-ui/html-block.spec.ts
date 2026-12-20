/**
 * Блок ``html``: iframe c opaque origin (``sandbox="allow-scripts"``), CSP в srcdoc, мост
 * ``flowUi`` — state по ``data-bind``, ``send`` → ``onAction``, ``setValue`` → ``onValue``,
 * ошибки автора видны под блоком.
 */

import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import '@platform/lib/flow-ui/blocks/html.js';
import { FLOW_UI_HTML_CSP, FLOW_UI_HTML_MIN_HEIGHT, FLOW_UI_HTML_SANDBOX, FLOW_UI_HTML_THEME_FALLBACKS, readThemeTokens } from '@platform/lib/flow-ui/runtime/html-sandbox.js';
import {q, qs, type TestEl} from '../helpers/dom.js';

function htmlBlock(source: string, { field = null, height = 'auto', fields = [] }: { field?: string | null; height?: string; fields?: string[] } = {}) {
    return { block_id: 'custom', type: 'html', visible_when: null, source, height, fields, field };
}

async function mount(block: unknown, { state = {}, onAction = null, onValue = null, readonly = false }: { state?: Record<string, unknown>; onAction?: ((name: string, payload: unknown) => void) | null; onValue?: ((value: unknown) => void) | null; readonly?: boolean } = {}) {
    const events: { kind: string }[] = [];
    const element = await fixture<TestEl>(html`<flow-ui-html-block
        .block=${block}
        .state=${state}
        .onAction=${onAction}
        .onValue=${onValue}
        .onBridgeEvent=${(event: { kind: string }) => events.push(event)}
        ?readonly=${readonly}
    ></flow-ui-html-block>`);
    const iframe = qs(element.renderRoot, 'iframe');
    await new Promise<void>((resolve) => {
        if (iframe.contentDocument && iframe.contentDocument.readyState === 'complete' && iframe.contentDocument.body.childElementCount > 0) resolve();
        else iframe.addEventListener('load', () => resolve(), { once: true });
    });
    return { element, iframe, events };
}

describe('flow-ui-html-block', function () {
    this.timeout(10_000);

    afterEach(() => fixtureCleanup());

    it('renders an isolated iframe with the fixed CSP and binds state into the document', async () => {
        const { element, iframe, events } = await mount(
            htmlBlock('<p id="who" data-bind="customer.name"></p><p data-show="vip" id="vip">VIP</p>'),
            { state: { customer: { name: 'Анна' }, vip: false } },
        );
        expect(iframe.getAttribute('sandbox')).to.equal(FLOW_UI_HTML_SANDBOX);
        expect(FLOW_UI_HTML_SANDBOX).to.not.contain('allow-same-origin');
        expect(iframe.srcdoc).to.contain(`<meta http-equiv="Content-Security-Policy" content="${FLOW_UI_HTML_CSP}">`);
        expect(iframe.contentDocument, 'opaque origin must hide the document').to.equal(null);
        await waitUntil(() => element._height !== FLOW_UI_HTML_MIN_HEIGHT, 'iframe did not report its height', { timeout: 4000 });
        expect(events.filter((event) => event.kind === 'error')).to.deep.equal([]);
        expect(q(element.renderRoot, '.error')).to.equal(null);
    });

    it('tracks the host color scheme without reloading the sandbox or changing state', async () => {
        const root = document.documentElement;
        const theme = root.getAttribute('data-theme');
        const scheme = root.style.colorScheme;
        const seen: string[] = [];
        try {
            root.style.colorScheme = 'light';
            root.dataset.theme = 'light';
            const { element, iframe } = await mount(htmlBlock(`
                <style>:root { color-scheme: light dark; }</style>
                <script>
                    const report = () => flowUi.send(getComputedStyle(document.documentElement).colorScheme, {});
                    new MutationObserver(report).observe(document.getElementById('flow-ui-theme'), { childList: true });
                    report();
                </script>`), { onAction: (scheme: string) => seen.push(scheme) });
            await waitUntil(() => seen.includes('light'));
            root.style.colorScheme = 'dark';
            root.dataset.theme = 'dark';
            await waitUntil(() => seen.includes('dark'));
            expect(q(element.renderRoot, 'iframe')).to.equal(iframe);
        } finally {
            root.style.colorScheme = scheme;
            if (theme === null) root.removeAttribute('data-theme');
            else root.setAttribute('data-theme', theme);
        }
    });

    it('routes flowUi.send and flowUi.setValue through the bridge and rejects them in readonly mode', async () => {
        const actions: unknown[] = [];
        const values: unknown[] = [];
        const source = '<script>flowUi.onChange((state) => { if (state.ready) { flowUi.send("save", { plan: "pro" }); flowUi.setValue(state.ready); } });</script>';
        const { element, events } = await mount(htmlBlock(source, { field: 'answer', fields: ['ready'] }), {
            state: { ready: 'yes' },
            onAction: (name: string, payload: unknown) => actions.push({ name, payload }),
            onValue: (value: unknown) => values.push(value),
        });
        await waitUntil(() => actions.length > 0 && values.length > 0, 'bridge messages did not arrive', { timeout: 4000 });
        expect(actions[0]).to.deep.equal({ name: 'save', payload: { plan: 'pro' } });
        expect(values[0]).to.equal('yes');
        expect(events.map((event) => event.kind)).to.include.members(['action', 'value']);

        element.readonly = true;
        element.state = { ready: 'again' };
        await elementUpdated(element);
        await waitUntil(() => events.filter((event) => event.kind === 'action').length >= 2, 'second action not observed', { timeout: 4000 });
        expect(actions).to.have.length(1);
    });

    it('surfaces author script errors under the block', async () => {
        const { element } = await mount(htmlBlock('<script>throw new Error("boom")</script>'));
        await waitUntil(() => q(element.renderRoot, '.error') !== null, 'error was not reported', { timeout: 4000 });
        expect(qs(element.renderRoot, '.error').textContent).to.contain('boom');
    });

    it('reattaches the sandbox after the host is moved in the document', async () => {
        const { element } = await mount(
            htmlBlock('<p data-bind="title"></p><div style="height:72px">pad</div>'),
            { state: { title: 'Hi' } },
        );
        await waitUntil(() => element._height > FLOW_UI_HTML_MIN_HEIGHT, 'iframe did not report its height', { timeout: 4000 });
        const holder = (document.createElement('div') as TestEl);
        document.body.appendChild(holder);
        holder.appendChild(element);
        await waitUntil(() => element._bridge !== null, 'bridge was not reattached after move');
        await waitUntil(() => element._height > FLOW_UI_HTML_MIN_HEIGHT, 'iframe did not report height after move', { timeout: 4000 });
        holder.remove();
    });

    it('shrinks back after hiding content without remounting the frame', async () => {
        const { element, iframe, events } = await mount(
            htmlBlock('<div data-show="expanded" style="height:240px"></div>'),
            { state: { expanded: true } },
        );
        await waitUntil(() => element._height === 240);
        element.state = { expanded: false };
        await waitUntil(() => element._height === FLOW_UI_HTML_MIN_HEIGHT);
        expect(q(element.renderRoot, 'iframe')).to.equal(iframe);
        expect(events.filter(event => event.kind === 'error')).to.deep.equal([]);
    });

    it('reports content height even when an overflow:hidden ancestor is shorter than the document', async () => {
        const wrap = await fixture<TestEl>(html`<div style="height:40px;overflow:hidden;width:640px">
            <flow-ui-html-block .block=${htmlBlock('<p>title</p><div style="height:96px">pad</div>')} .state=${{}}></flow-ui-html-block>
        </div>`);
        const element = qs(wrap!, 'flow-ui-html-block');
        await waitUntil(() => element._height > 40, 'iframe stayed at the clipped host height', { timeout: 4000 });
    });

    it('keeps author placeholder text when the bound path is missing from state', async () => {
        const probes: unknown[] = [];
        const source = '<h3 id="t" data-bind="title">Заголовок</h3>'
            + '<script>flowUi.onChange(() => { flowUi.send("probe", { text: document.getElementById("t").textContent }); });</script>';
        await mount(htmlBlock(source), {
            state: {},
            onAction: (_name: string, payload: unknown) => probes.push(payload),
        });
        await waitUntil(() => probes.length > 0, 'bind probe did not arrive', { timeout: 4000 });
        expect(probes[0]).to.have.property('text', 'Заголовок');
    });

    it('reload() rebuilds srcdoc even when source is unchanged', async () => {
        const { element } = await mount(
            htmlBlock('<p data-bind="title"></p><div style="height:48px">pad</div>'),
            { state: { title: 'Hi' } },
        );
        element.reload();
        await elementUpdated(element);
        await waitUntil(
            () => (q(element.renderRoot, 'iframe')?.srcdoc || '').includes('<!--r1-->'),
            'reload did not rewrite srcdoc',
            { timeout: 4000 },
        );
        expect(qs(element.renderRoot, 'iframe').srcdoc).to.contain('<p data-bind="title"></p>');
    });

    it('writes srcdoc on the first paint so a later portal cannot clear a blank iframe', async () => {
        const { iframe } = await mount(htmlBlock('<p id="card">hello-card</p>'));
        expect(iframe.srcdoc).to.contain('<p id="card">hello-card</p>');
        expect(iframe.srcdoc).to.contain(`--flow-ui-text:${FLOW_UI_HTML_THEME_FALLBACKS['--flow-ui-text']}`);
    });

    it('readThemeTokens prefers an ancestor token over the dark fallbacks', () => {
        document.documentElement.style.setProperty('--flow-ui-text', 'rgb(1, 2, 3)');
        const host = (document.createElement('div') as TestEl);
        try {
            expect(readThemeTokens(host)['--flow-ui-text']).to.equal('rgb(1, 2, 3)');
            expect(readThemeTokens(host)['--flow-ui-surface']).to.equal(FLOW_UI_HTML_THEME_FALLBACKS['--flow-ui-surface']);
        } finally {
            document.documentElement.style.removeProperty('--flow-ui-text');
        }
    });

    it('readThemeTokens fills missing tokens with dark fallbacks', () => {
        const host = (document.createElement('div') as TestEl);
        expect(readThemeTokens(host)['--flow-ui-surface']).to.equal(FLOW_UI_HTML_THEME_FALLBACKS['--flow-ui-surface']);
    });
});
