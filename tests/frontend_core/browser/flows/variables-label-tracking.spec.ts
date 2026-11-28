/**
 * Подписи переменных flow используют общий широкий трекинг и общий отступ ячейки.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import companyVariablesEn from '../../../../core/i18n/translations/en/company_variables.json' with { type: 'json' };
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { secretsVariableVersionsLoadOp } from '@platform/lib/events/resources/secrets-variable-versions.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/flows/ui/modals/flows-variables-modal.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/variables-label-tracking.png';
const realRequest = platformWs.request;

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedFlows() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        {
            locale: 'en',
            bundle: { ...previous, flows: flowsEn, company_variables: companyVariablesEn },
        },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function modalRoot(): HTMLElement {
    const modal = document.querySelector('flows-variables-modal');
    if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) {
        throw new Error('variables modal required');
    }
    return modal;
}

describe('variables label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        platformWs.request = (opts) => {
            if (opts.type === 'secrets/variables/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [editorResource, secretsVariablesResource, secretsVariableVersionsLoadOp],
        });
        seedFlows();
        getPlatformBus().dispatch('flows/editor/flow_loaded', {
            flow: {
                flow_id: 'support_desk',
                name: 'Support desk',
                nodes: { start: { node_id: 'start', node_type: 'start' } },
                edges: [],
                entry: 'start',
                variables: {
                    api_base: { value: 'https://example.com', secret: false },
                },
                resources: {},
            },
            branchId: null,
        }, { source: 'local' });
        await loadTokens();
        await setViewport({ width: 1280, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('flows-variables-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('подписи переменных стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="section" style="display:none;font-size:var(--text-sm);letter-spacing:var(--tracking-wide);"></span>
                <span id="col" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="pad" style="display:none;padding:var(--space-3);"></span>
                <platform-modal-stack></platform-modal-stack>
            </div>
        `);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'flows.variables',
            props: { scope: 'flow', flowId: 'support_desk', skipEnterMotion: true },
        });
        await elementUpdated(stage);
        seedFlows();
        await waitUntil(() => {
            const modal = document.querySelector('flows-variables-modal');
            if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) return false;
            const title = modal.shadowRoot.querySelector('.modal-title');
            const text = modal.shadowRoot.textContent ?? '';
            return title instanceof HTMLElement
                && title.textContent === 'Flow variables'
                && text.includes('Variables for this flow')
                && text.includes('api_base')
                && text.includes('https://example.com');
        }, 'variables ready', { timeout: 4000 });

        const sectionProbe = document.querySelector('#section');
        const colProbe = document.querySelector('#col');
        const pad = document.querySelector('#pad');
        const section = modalRoot().shadowRoot?.querySelector('.flows-vars-section-title');
        const heading = modalRoot().shadowRoot?.querySelector('th');
        if (!(sectionProbe instanceof HTMLElement) || !(colProbe instanceof HTMLElement) || !(pad instanceof HTMLElement)) {
            throw new Error('variables probes required');
        }
        if (!(section instanceof HTMLElement) || !(heading instanceof HTMLElement)) {
            throw new Error('variables headings required');
        }
        expect(getComputedStyle(section).letterSpacing).to.equal(getComputedStyle(sectionProbe).letterSpacing);
        expect(getComputedStyle(heading).letterSpacing).to.equal(getComputedStyle(colProbe).letterSpacing);
        expect(getComputedStyle(heading).paddingTop).to.equal(getComputedStyle(pad).paddingTop);

        const panel = modalRoot().shadowRoot?.querySelector('.modal');
        const company = modalRoot().shadowRoot?.querySelector('platform-company-variables-panel');
        if (!(panel instanceof HTMLElement) || !(company instanceof HTMLElement)) {
            throw new Error('variables panel required');
        }
        const panelBox = panel.getBoundingClientRect();
        const companyBox = company.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: panelBox.x,
            y: panelBox.y,
            width: panelBox.width,
            height: Math.ceil(companyBox.bottom - panelBox.top + 24),
        });
    });
});
