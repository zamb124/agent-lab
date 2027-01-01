import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixtureCleanup, expect, waitUntil, elementUpdated, nextFrame } from '../browser/helpers/render.js';
import { bootstrapLocalizedTestBus } from '../browser/helpers/reset.js';
import { q, qs, qsa, shadow } from '../browser/helpers/dom.js';
import { watchCopies, mount, mountException } from '../browser/flows/paused-editor.js';
import { codeDebugOp, codeLspSessionOp } from '../../../apps/flows/ui/events/resources/code.resource.js';

describe('paused editor touch inspection', () => {
    afterEach(() => fixtureCleanup());

    it('exposes separate copy targets without hover and restores the bottom drawer by tap', async function () {
        this.timeout(20000);
        await setViewport({width: 390, height: 720});
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] });
        const editor = await mount('python', 'def run(args, state):\n    total = 20\n    return total');
        const panel = qs(shadow(editor), '.debug-state');
        const values = shadow(qs(panel, 'flows-debug-inspector'));
        const copies = watchCopies();
        const tap = async (target: HTMLElement) => {
            const box = target.getBoundingClientRect();
            await executeServerCommand('tap-control', {x: box.left + box.width / 2, y: box.top + box.height / 2});
        };
        const toggle = qs(panel, '[data-expand-panel]');
        await nextFrame();
        const height = panel.offsetHeight;
        await tap(toggle);
        await waitUntil(() => panel.offsetHeight > height && panel.open);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-debug-drawer.png', x: 8, y: 8, width: 374, height: 420,
        });
        const first = qs(values, '.line');
        for (const [part, text] of [['name', 'total'], ['value', '20']]) {
            const button = qs(first, '[data-copy="' + part + '"]');
            expect(getComputedStyle(button).opacity).to.equal('1');
            expect(button.offsetWidth).to.be.at.least(48);
            expect(button.offsetHeight).to.be.at.least(48);
            await tap(button);
            await waitUntil(() => copies.length === 1);
            expect(copies.shift()).to.deep.include({text});
        }
        await tap(toggle);
        await waitUntil(() => panel.offsetHeight === height && panel.open);
    });

    it('keeps the debugger controls tappable with the timer and a long line number', async function () {
        this.timeout(20000);
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] });
        const editor = await mount('python', 'def run(args, state):\n    total = 20\n    return total');
        editor._debugId = 'running';
        editor._seconds = 14;
        editor._snapshot.pause.line = 12345;
        await elementUpdated(editor);
        try {
            for (const width of [320, 360, 390, 446, 480, 768]) {
                await setViewport({width, height: 640});
                await nextFrame();
                const bar = qs(shadow(editor), '.debug-tools');
                const folded = width <= 446;
                await waitUntil(() => Boolean(q(bar, '.toolbar-more')) === folded &&
                    Boolean(q(bar, '.toolbar-options .debug-info')) === (width <= 360), 'responsive toolbar ' + width);
                const controls = qsa(bar, '[data-debug]');
                expect(controls.map(el => el.dataset.debug)).to.deep.equal(['continue', 'over', 'into', 'out', 'stop']);
                const expand = qs(bar, '.editor-header-trailing');
                const more = q(bar, '.toolbar-more');
                const inline = [...qsa(bar, '[data-debug]:not([menu-item]), .toolbar-more'), expand];
                const boxes = inline.map(control => qs(shadow(control), 'button').getBoundingClientRect());
                expect(boxes).to.have.length(folded ? 5 : 6);
                expect(bar.scrollWidth, 'toolbar width ' + width).to.be.at.most(bar.clientWidth);
                expect(qs(bar, '.debug-controls').scrollWidth).to.be.at.most(qs(bar, '.debug-controls').clientWidth);
                expect(new Set(boxes.map(box => box.top)).size).to.equal(1);
                expect(bar.getBoundingClientRect().height).to.be.at.most(58);
                // Compact buttons extend the hit area beyond the glyph. Check the real
                // target at the outermost pixels on all four sides, including WebKit.
                const last = boxes[boxes.length - 1]!;
                expect(last.left + last.width / 2 + 24).to.be.closeTo(bar.getBoundingClientRect().right, 5);
                let previous = -Infinity;
                for (const [index, box] of boxes.entries()) {
                    const x = box.left + box.width / 2;
                    const y = box.top + box.height / 2;
                    expect(x - previous).to.be.at.least(48);
                    previous = x;
                    const target = inline[index]!;
                    for (const [dx, dy] of [[-23.5, 0], [23.5, 0], [0, -23.5], [0, 23.5]] as const) {
                        const hit = shadow(editor).elementFromPoint(x + dx, y + dy);
                        expect(hit, width + 'px control ' + index + ' at ' + [dx, dy]).to.equal(target);
                    }
                }
                if (folded) {
                    if (!more) throw new Error('Missing overflow');
                    const button = more.getBoundingClientRect();
                    const tap = () => executeServerCommand('tap-control', {
                        x: button.left + button.width / 2, y: button.top + button.height / 2,
                    });
                    await tap();
                    const options = qs(bar, '.toolbar-options');
                    await waitUntil(() => options.getBoundingClientRect().width > 0);
                    await nextFrame();
                    expect(options.getBoundingClientRect().left).to.be.at.least(0);
                    expect(options.getBoundingClientRect().right).to.be.at.most(width);
                    const actions = qsa(options, '[data-debug]');
                    expect(actions.map(action => action.dataset.debug)).to.deep.equal(['into', 'out']);
                    for (const action of actions) {
                        expect(qs(shadow(action), 'button').offsetHeight).to.be.at.least(48);
                        expect(action.scrollWidth).to.be.at.most(action.clientWidth);
                    }
                    expect(actions[0]!.getBoundingClientRect().bottom).to.be.at.most(actions[1]!.getBoundingClientRect().top);
                    await executeServerCommand('review-screenshot', {
                        path: '/tmp/flows-debug-more-' + width + '.png', x: 8, y: 8, width: width - 16, height: 420,
                    });
                    await tap();
                    await waitUntil(() => options.getBoundingClientRect().width === 0);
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

    it('selects and closes exception frames on a phone without moving the editor offscreen', async function () {
        this.timeout(20000);
        await setViewport({width: 360, height: 640});
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] });
        const editor = await mountException();
        const root = shadow(editor);
        const panel = qs(root, 'flows-exception-inspector');
        const caller = qs(shadow(panel), '[data-frame="1"]');
        caller.scrollIntoView({block: 'nearest'});
        await nextFrame();
        const bounds = caller.getBoundingClientRect();
        expect(bounds.height).to.be.at.least(44);
        await executeServerCommand('tap-control', {x: bounds.x + 80, y: bounds.y + bounds.height / 2});
        await waitUntil(() => q(root, '.cm-caller-line'), 'caller');
        expect(qs(root, '.cm-caller-line').getBoundingClientRect().bottom).to.be.at.most(panel.getBoundingClientRect().top);
        expect(qs(root, '.cm-exception-line').textContent).to.contain('total / count');
        expect(panel.scrollWidth).to.be.at.most(panel.clientWidth);
        await executeServerCommand('activate-button', {name: 'Закрыть стек', touch: true});
        await waitUntil(() => !q(root, 'flows-exception-inspector'));
        await executeServerCommand('activate-button', {name: 'Стек вызовов', touch: true});
        await waitUntil(() => q(root, '.cm-caller-line'));
    });

    it('returns to an intact draft after inspecting the read-only version by touch', async function () {
        this.timeout(20000);
        await setViewport({width: 360, height: 640});
        await bootstrapLocalizedTestBus('flows', { factories: [codeDebugOp, codeLspSessionOp] });
        const editor = await mountException();
        const root = shadow(editor);
        const draft = '# draft\n' + editor.value;
        editor.value = draft;
        await elementUpdated(editor);
        await executeServerCommand('activate-button', {name: 'Открыть версию запуска', touch: true});
        await waitUntil(() => q(root, '#review .cm-exception-line'));
        const revision = qs(root, '.revision');
        const back = qs(root, '[data-return-draft]');
        expect(revision.scrollWidth).to.be.at.most(revision.clientWidth);
        expect(back.getBoundingClientRect().height).to.be.at.least(44);
        expect(back.getBoundingClientRect().right).to.be.at.most(360);
        expect(qs(root, '#draft').getBoundingClientRect().height).to.equal(0);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-debug-revision.png', x: 8, y: 8, width: 344, height: 420,
        });
        await executeServerCommand('activate-button', {name: 'К черновику', touch: true});
        await waitUntil(() => !q(root, '#review'));
        expect(editor.value).to.equal(draft);
        expect(qs(root, '#draft .cm-content').textContent).to.contain('# draft');
        expect(q(root, '.cm-exception-line')).to.equal(null);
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
