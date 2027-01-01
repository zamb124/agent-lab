import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixtureCleanup, expect, waitUntil, elementUpdated, nextFrame } from '../browser/helpers/render.js';
import { bootstrapLocalizedTestBus } from '../browser/helpers/reset.js';
import { q, qs, qsa, shadow } from '../browser/helpers/dom.js';
import { mount } from '../browser/flows/paused-editor.js';
import { codeDebugOp, codeLspSessionOp } from '../../../apps/flows/ui/events/resources/code.resource.js';

describe('paused editor touch inspection', () => {
    afterEach(() => fixtureCleanup());

    it('keeps the debugger controls tappable with the timer and a long line number', async function () {
        this.timeout(20000);
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] });
        const editor = await mount('python', 'def run(args, state):\n    total = 20\n    return total');
        editor._debugId = 'running';
        editor._seconds = 14;
        editor._snapshot.pause.line = 12345;
        await elementUpdated(editor);
        try {
            for (const width of [320, 390, 768]) {
                await setViewport({width, height: 640});
                await nextFrame();
                const bar = qs(shadow(editor), '.debug-tools');
                const boxes = qsa(bar, '[data-debug]').map(control => control.getBoundingClientRect());
                expect(boxes).to.have.length(5);
                expect(bar.scrollWidth).to.be.at.most(bar.clientWidth);
                expect(new Set(boxes.map(box => box.top)).size).to.equal(1);
                for (const [index, box] of boxes.entries()) {
                    expect(Math.min(box.width, box.height)).to.be.at.least(48);
                    if (index) expect(box.left).to.be.at.least(boxes[index - 1]!.right);
                }
                const time = qs(bar, '.debug-time[data-low=true]');
                expect(time.textContent).to.contain('0:14');
                expect(time.getBoundingClientRect().right).to.be.at.most(bar.getBoundingClientRect().right);
                expect(qs(bar, '.debug-position').textContent).to.contain('12345');
            }
        } finally {
            editor._debugId = '';
        }
    });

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
