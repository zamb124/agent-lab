import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixtureCleanup, expect, waitUntil, elementUpdated, nextFrame } from '../browser/helpers/render.js';
import { bootstrapLocalizedTestBus } from '../browser/helpers/reset.js';
import { q, qs, shadow } from '../browser/helpers/dom.js';
import { mount } from '../browser/flows/paused-editor.js';
import { codeDebugOp, codeLspSessionOp } from '../../../apps/flows/ui/events/resources/code.resource.js';

describe('paused editor touch inspection', () => {
    afterEach(() => fixtureCleanup());

    it('taps assigned and unassigned names without changing the source', async function () {
        this.timeout(20000);
        await setViewport({width: 390, height: 720});
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] });
        const source = 'def run(args, state):\n    total = 20\n    next_value = total + 1';
        const editor = await mount('python', source);
        editor.readonly = true;
        await elementUpdated(editor);
        const view = editor._editorView;
        const tap = async (name: string) => {
            await nextFrame();
            const {left, top, bottom} = view.coordsAtPos(source.lastIndexOf(name) + 2);
            await executeServerCommand('tap-control', {x: left, y: (top + bottom) / 2});
            await waitUntil(() => {
                const tip = q(document, '.cm-debug-inspector');
                return tip && q(shadow(tip), '.name')?.textContent === name;
            }, name);
            const tip = qs(document, '.cm-debug-inspector');
            await nextFrame();
            expect(tip.getBoundingClientRect().right).to.be.at.most(390);
            return shadow(tip);
        };
        expect(qs(await tap('total'), '.value').textContent).to.equal('20');
        expect(qs(await tap('next_value'), '.note').textContent).to.equal('Значения ещё нет');
        expect(view.state.doc.toString()).to.equal(source);
    });
});
