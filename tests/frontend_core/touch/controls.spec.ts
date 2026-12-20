import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated, waitUntil } from '../browser/helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../browser/helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../browser/helpers/dom.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-picker-card.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/fields/platform-field.js';

async function tap(control: HTMLElement): Promise<void> {
    const r = control.getBoundingClientRect();
    await executeServerCommand('tap-control', { x: r.left + r.width / 2, y: r.top + r.height / 2 });
}

function checkTargets(container: HTMLElement, ...targets: HTMLElement[]): void {
    const rects = targets.map(el => el.getBoundingClientRect());
    for (const [index, rect] of rects.entries()) {
        const label = targets[index]?.outerHTML.slice(0, 90);
        expect(rect.width, label).to.be.at.least(48);
        expect(rect.height, label).to.be.at.least(48);
        expect(rect.left, label).to.be.at.least(0);
        expect(rect.right, label).to.be.at.most(innerWidth);
        for (const other of rects.slice(index + 1)) {
            const separated = rect.right <= other.left || other.right <= rect.left
                || rect.bottom <= other.top || other.bottom <= rect.top;
            expect(separated, label).to.be.true;
        }
    }
    expect(container.scrollWidth).to.be.at.most(container.clientWidth);
}

describe('Touch controls', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        document.body.style.margin = '0';
        expect(matchMedia('(pointer: coarse)').matches).to.be.true;
    });

    for (const theme of ['light', 'dark']) {
        for (const width of [320, 390]) {
            it(`${theme} / ${width} – distinct tap targets and one event per gesture`, async function () {
                this.timeout(15_000); // Each tap and the final screenshot cross the Playwright bridge.
                await setViewport({width, height: 844});
                expect(innerWidth).to.equal(width);
                const clicks: string[] = [];
                const changes: (string | number | boolean)[] = [];
                const stage = await fixture<TestEl>(html`
                    <section style="display:grid;gap:8px;padding:12px;background:var(--bg-surface)"
                        @change=${(event: CustomEvent<{value:string | number | boolean}>) => changes.push(event.detail.value)}>
                        <div>
                            <platform-button secondary @click=${() => clicks.push('save')}>Сохранить</platform-button>
                            <platform-button icon-only density="dense" disabled aria-label="Удалить"
                                @click=${() => clicks.push('disabled')}>×</platform-button>
                            <platform-button loading @click=${() => clicks.push('loading')}>Далее</platform-button>
                        </div>
                        <platform-field mode="edit" type="boolean" label="Доступ по ссылке" .value=${false}></platform-field>
                        <platform-segmented-control full-width density="compact" value="a"
                            .items=${[{value:'a', label:'День'}, {value:'b', label:'Неделя', closable:true}, {value:'c', label:'Год', disabled:true}]}
                            @segment-close=${() => clicks.push('close')}></platform-segmented-control>
                        <platform-field label="Лимит" type="number" mode="edit" .value=${2} pill-density="dense"></platform-field>
                        <platform-picker-card row icon="folder" title="Выбрать" @select=${() => clicks.push('pick')}>
                            <platform-button slot="action" icon-only aria-label="Добавить" @click=${() => clicks.push('add')}>+</platform-button>
                        </platform-picker-card>
                    </section>`);
                document.documentElement.dataset.theme = theme;
                await elementUpdated(stage);
                const inner = (parent: Element, selector: string) => qs(shadow(parent), selector);
                const buttons = Array.from(stage.querySelectorAll('platform-button'), el => inner(el, 'button'));
                const bool = qs(stage, '[type=boolean]');
                const toggle = inner(inner(inner(bool, 'platform-field-boolean'), 'platform-switch'), 'button');
                const group = qs(stage, 'platform-segmented-control');
                const segments = Array.from(shadow(group).querySelectorAll('button'));
                const number = inner(qs(stage, '[type=number]'), 'platform-field-number');
                const down = inner(number, '.field-pill-number-spin-btn-down');
                const up = inner(number, '.field-pill-number-spin-btn-up');
                const card = inner(qs(stage, 'platform-picker-card'), 'button');
                checkTargets(stage, ...buttons, toggle, ...segments, down, up, card);
                for (const button of buttons) await tap(button);
                await tap(card);
                await tap(inner(bool, '.bool-label'));
                await tap(toggle);
                for (const segment of segments) await tap(segment);
                await tap(up);
                await tap(down);
                expect(clicks).to.deep.equal(['save', 'add', 'pick', 'close']);
                expect(changes).to.deep.equal([true, false, 'b', 2.1, 2]);
                expect(inner(group, '[aria-pressed=true]').textContent?.trim()).to.equal('Неделя');
                await elementUpdated(stage);
                await waitUntil(() => ![toggle, ...segments, up, down, card].some(el => el.matches(':active')),
                    'tap state released');
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                const targets = [...buttons, toggle, ...segments, up, down, card];
                const transitions = targets.flatMap(el => el.getAnimations({subtree: true}))
                    .filter(animation => animation.effect?.getTiming().iterations !== Infinity);
                await Promise.allSettled(transitions.map(animation => animation.finished));
                await document.fonts.ready;
                const selected = inner(group, '[aria-pressed=true]');
                const first = inner(group, 'button');
                expect(getComputedStyle(first).backgroundColor).not.to.equal(getComputedStyle(selected).backgroundColor);
                expect(selected.clientWidth - qs(selected, '.segment-label').offsetWidth).to.be.at.least(12);
                const { x, y, width: w, height } = stage.getBoundingClientRect();
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/linnex-touch-${theme}-${width}-${devicePixelRatio}.png`, x, y, width: w, height,
                });
            });
        }
    }
});
