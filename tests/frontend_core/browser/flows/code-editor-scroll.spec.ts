/**
 * flows-code-editor — размеры и скролл CodeMirror для длинного JSON.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories, registerFactory, getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-code-editor.js';
import '@platform/lib/components/platform-json-editor.js';
import '@platform/lib/components/platform-markdown-editor.js';
import { codeDebugOp, codeLspSessionOp } from '../../../../apps/flows/ui/events/resources/code.resource.js';
import '../../../../apps/flows/ui/components/editors/flows-code-editor.js';
import '../../../../apps/flows/ui/modals/flows-raw-json-modal.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

function bootstrap() {
    registerFactory(codeDebugOp);
    registerFactory(codeLspSessionOp);
    const collected = collectFactories([codeDebugOp, codeLspSessionOp]);
    bootstrapTestBus({ slices: collected.slices });
}

describe('flows-code-editor scroll sizing', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrap();
    });
    afterEach(() => {
        for (const el of qsa(document!, 'flows-raw-json-modal')) {
            el.remove();
        }
        fixtureCleanup();
    });

    it('codemirror lazy chunk exposes all isolated runner language modes', async function () {
        // This cold import includes all five grammars served by the test dev server.
        this.timeout(20_000);
        const cm = await import('@platform/lib/codemirror/codemirror-lazy.js');
        expect(cm.python).to.be.a('function');
        expect(cm.javascript).to.be.a('function');
        expect(cm.go).to.be.a('function');
        expect(cm.csharp).to.be.a('function');
        expect(cm.json).to.be.a('function');
        expect(cm.codeClient).to.be.a('function');
        for (const id of ['python', 'javascript', 'typescript', 'go', 'csharp']) {
            expect(cm.codeLanguage(id)).to.exist;
        }
    });

    it('переключает фон и нумерацию строк всех редакторов вместе с темой страницы', async () => {
        await ensureTokensLoaded();
        const root = document.documentElement;
        const original = root.dataset.theme;
        try {
            root.dataset.theme = 'light';
            const host = await fixture<TestEl>(html`
                <div>
                    <span style="background:var(--island-panel-bg);color:var(--text-primary)"></span>
                    <flows-code-editor language="json" .disableLsp=${true}></flows-code-editor>
                    <platform-code-editor language="json"></platform-code-editor>
                    <platform-json-editor></platform-json-editor>
                    <platform-markdown-editor value="Prompt"></platform-markdown-editor>
                </div>
            `);
            const editors = Array.from(host.children).slice(1);
            const sample = qs(host, 'span');
            await waitUntil(() => editors.every(el => q(shadow(el), '.cm-gutters')));
            const markdown = qs(host, 'platform-markdown-editor');
            const line = qs(shadow(markdown), '.cm-line');
            for (const theme of ['light', 'dark', 'light']) {
                root.dataset.theme = theme;
                await waitUntil(() => editors.every(el =>
                    getComputedStyle(qs(shadow(el), '.cm-gutters')).backgroundColor === getComputedStyle(sample).backgroundColor,
                ));
                await waitUntil(() => getComputedStyle(line).color === getComputedStyle(sample).color);
                expect(line.textContent).to.equal('Prompt');
            }
        } finally {
            if (original === undefined) delete root.dataset.theme;
            else root.dataset.theme = original;
        }
    });

    it('JSON выходит из обрезанного контейнера и возвращается по Escape без сброса прокрутки страницы', async () => {
        const host = await fixture<TestEl>(html`<div style="contain:paint;height:120px;width:240px">
            <platform-json-editor value="{}"></platform-json-editor>
        </div>`);
        const editor = qs(host, 'platform-json-editor');
        const previous = document.body.style.overflow;
        try {
            document.body.style.overflow = 'clip';
            qs(shadow(editor), '.editor-header-trailing').click();
            await elementUpdated(editor);
            expect(editor.matches(':popover-open')).to.equal(true);
            expect(editor.getBoundingClientRect().height).to.equal(innerHeight);
            const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
            document.dispatchEvent(escape);
            await elementUpdated(editor);
            expect(escape.defaultPrevented).to.equal(true);
            expect(editor.matches(':popover-open')).to.equal(false);
            expect(document.body.style.overflow).to.equal('clip');
        } finally {
            document.body.style.overflow = previous;
        }
    });

    it('не раздувает ширину контейнера на длинной JSON-строке и даёт вертикальный скролл', async () => {
        const longText = 'x'.repeat(6000);
        const json = JSON.stringify({ attributes: { 'platform.llm.request': longText } }, null, 2);
        const host = await fixture<TestEl>(html`
            <div style="width: 360px; height: 220px; display: flex; min-width: 0;">
                <flows-code-editor
                    language="json"
                    readonly
                    fill-parent
                    .value=${json}
                ></flows-code-editor>
            </div>
        `);
        const editor = qs(host!, 'flows-code-editor');

        await waitUntil(() => q(shadow(editor), '.cm-editor'), 'CodeMirror mounted');
        await elementUpdated(editor);

        const cmEditor = qs(shadow(editor), '.cm-editor');
        const scroller = qs(shadow(editor), '.cm-scroller');
        const content = qs(shadow(editor), '.cm-content');

        expect(cmEditor.clientWidth).to.be.at.most(360);
        expect(scroller.clientWidth).to.be.at.most(360);
        expect(content.classList.contains('cm-lineWrapping')).to.equal(true);
        expect(scroller.scrollHeight).to.be.greaterThan(scroller.clientHeight);
    });

    it('raw JSON modal mounts editor as fill-parent without toolbar, so modal scrolling stays inside CodeMirror', async () => {
        const longPayload = {
            rows: Array.from({ length: 220 }, (_, index) => ({
                index,
                text: `row-${index}-${'x'.repeat(120)}`,
            })),
        };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'flows.raw_json',
            props: { value: longPayload },
        });
        await elementUpdated(stack);

        await waitUntil(
            () => q(document!, 'flows-raw-json-modal'),
            'raw JSON modal mounted',
        );
        const modal = qs(document!, 'flows-raw-json-modal');
        await waitUntil(
            () => q(shadow(modal), 'flows-code-editor'),
            'raw JSON editor mounted',
        );
        const editor = qs(shadow(modal), 'flows-code-editor');
        await waitUntil(
            () => q(shadow(editor), '.cm-editor'),
            'CodeMirror mounted in raw JSON modal',
        );

        const scroller = qs(shadow(editor), '.cm-scroller');
        expect(editor.fillParent).to.equal(true);
        expect(editor.hasAttribute('fill-parent')).to.equal(true);
        expect(editor.hasAttribute('fillparent')).to.equal(false);
        expect(editor.showToolbar).to.equal(false);
        expect(q(shadow(editor), '.editor-header')).to.equal(null);
        expect(scroller.scrollHeight).to.be.greaterThan(scroller.clientHeight);
    });
});
