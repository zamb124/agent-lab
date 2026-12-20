/**
 * Evaluation layout rhythm — side panel width aligned with CRM Networkle (324px).
 */

import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-run-toolbar.js';
import { setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded } from '../helpers/dom.js';
import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-suite-sidebar.js';
import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-results-matrix.js';
import {q, qs, shadow, type TestEl} from '../helpers/dom.js';

describe('flows evaluation layout rhythm', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('keeps all run controls within the available toolbar width', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`
            <flows-evaluation-run-toolbar
                .selectedSuite=${{ suite_id: 's1', name: 'Support quality assurance and response time' }}
                .selectedCase=${{ case_id: 'c1', name: 'Check customer delivery details' }}
                .selectedRun=${{ run_id: 'r1', state: 'failed', total_cases: 140, passed_cases: 105, failed_cases: 35 }}
            ></flows-evaluation-run-toolbar>`);
        for (const width of [1392, 1060, 768, 370, 300]) {
            el.style.width = `${width}px`;
            await elementUpdated(el);
            const bar = qs(shadow(el), '.toolbar-shell');
            const run = qs(shadow(el), '.actions platform-button[variant="primary"]');
            const bounds = bar.getBoundingClientRect();
            const action = run.getBoundingClientRect();
            expect(action.width).to.be.greaterThan(0);
            expect(action.right).to.be.at.most(bounds.right + 1);
            expect(bar.scrollWidth, `overflow at ${width}px`).to.be.at.most(bar.clientWidth + 1);
        }
    });

    it('leaves run accessible and reveals both stepper controls without clipping on narrow screens', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`
            <flows-evaluation-run-toolbar style="width: 296px; --flows-chrome-control-size: 32px"
                .selectedSuite=${{ name: 'Support' }}></flows-evaluation-run-toolbar>`);
        const root = shadow(el);
        const toggle = qs(root, '.options-toggle');
        const bar = qs(root, '.toolbar-shell');
        expect(bar.clientHeight).to.be.at.most(64);
        expect(qs(root, '.actions platform-button[variant="primary"]').clientWidth).to.be.greaterThan(0);
        expect(qs(root, '.scope').clientHeight).to.equal(0);
        const anchor = toggle.getBoundingClientRect();
        toggle.click();
        await elementUpdated(el);
        expect(toggle.getAttribute('aria-expanded')).to.equal('true');
        expect(toggle.getBoundingClientRect().left).to.equal(anchor.left);
        expect(toggle.getBoundingClientRect().top).to.equal(anchor.top);
        for (const width of [296, 370, 1060]) {
            el.style.width = `${width}px`;
            await elementUpdated(el);
            expect(bar.scrollWidth).to.be.at.most(bar.clientWidth + 1);
            for (const step of root.querySelectorAll('.stepper')) {
                const bounds = step.getBoundingClientRect();
                const controls = step.querySelectorAll('platform-button');
                expect(controls.length).to.equal(2);
                for (const control of controls) {
                    const face = qs(shadow(control), 'button').getBoundingClientRect();
                    expect(face.height).to.be.greaterThan(0);
                    expect(face.bottom).to.be.at.most(bounds.bottom);
                    expect(face.right).to.be.at.most(bounds.right);
                }
            }
        }
    });

    it('uses a single create action in each empty list', async () => {
        const sidebar = await fixture<TestEl>(html`<flows-evaluation-suite-sidebar></flows-evaluation-suite-sidebar>`);
        expect(shadow(sidebar).querySelector('platform-modal-search-field')).to.equal(null);
        const actions = shadow(sidebar).querySelectorAll<HTMLElement>('section:nth-child(-n+2) platform-button');
        expect(actions.length).to.equal(2);
        const created: string[] = [];
        for (const event of ['suite-create', 'case-create']) {
            sidebar.addEventListener(event, () => created.push(event));
        }
        for (const action of actions) {
            expect(action.hasAttribute('icon-only')).to.equal(false);
            qs(shadow(action), 'button').click();
        }
        expect(created).to.deep.equal(['suite-create', 'case-create']);
    });

    it('collapses the check catalog on phones and exposes the complete list on demand', async () => {
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            await ensureTokensLoaded();
            await setViewport({ width: 320, height: 620 });
            const el = await fixture<TestEl>(html`<flows-evaluation-suite-sidebar></flows-evaluation-suite-sidebar>`);
            const root = shadow(el);
            const toggle = qs(root, '.catalog-toggle');
            const list = qs(root, '.catalog-list');
            expect(list.clientHeight).to.equal(0);
            expect(toggle.clientWidth).to.be.greaterThan(0);
            qs(shadow(toggle), 'button').click();
            await elementUpdated(el);
            expect(toggle.getAttribute('aria-expanded')).to.equal('true');
            expect(list.clientHeight).to.be.greaterThan(0);
        } finally {
            await setViewport(viewport);
        }
    });

    it('evaluation sidebar rail uses side-panel width token at 1440px viewport', async () => {
        const wrap = await fixture<TestEl>(html`
            <div style="width: 1440px; --flows-side-panel-width: 324px; --flows-side-panel-min-width: 320px;">
                <flows-evaluation-suite-sidebar
                    .suites=${[{ suite_id: 's1', name: 'Suite' }]}
                    .cases=${[]}
                    .catalog=${[]}
                    selected-suite-id="s1"
                ></flows-evaluation-suite-sidebar>
            </div>
        `);
        await elementUpdated(wrap);

        const sidebar = qs(wrap!, 'flows-evaluation-suite-sidebar');
        const rail = qs(shadow(sidebar)!, '.rail');
        expect(rail).to.not.equal(null);

        const width = rail!.getBoundingClientRect().width;
        expect(width).to.be.at.least(320);
        expect(width).to.be.closeTo(324, 4);
    });

    it('results matrix case column matches side-panel width token', async () => {
        const wrap = await fixture<TestEl>(html`
            <div style="width: 1440px; --flows-side-panel-width: 324px; --flows-side-panel-min-width: 320px;">
                <flows-evaluation-results-matrix
                    .matrix=${{
                        cases: [{ case_id: 'c1', name: 'Case', tags: [] }],
                        runs: [{ run_id: 'run-abc12345', state: 'passed', average_score: 1 }],
                        cells: [],
                    }}
                    selected-run-id="run-abc12345"
                ></flows-evaluation-results-matrix>
            </div>
        `);
        await elementUpdated(wrap);

        const matrix = qs(wrap!, 'flows-evaluation-results-matrix');
        const caseCell = qs(shadow(matrix)!, '.case-cell');
        expect(caseCell).to.not.equal(null);

        const width = caseCell!.getBoundingClientRect().width;
        expect(width).to.be.at.least(320);
        expect(width).to.be.closeTo(324, 4);
    });
});
