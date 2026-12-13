/**
 * Evaluation layout rhythm — side panel width aligned with CRM Networkle (324px).
 */

import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-run-toolbar.js';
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
