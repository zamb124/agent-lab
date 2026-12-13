/**
 * Заголовки таблицы сессий используют общий широкий трекинг и общий отступ ячейки.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import { sessionsResource } from '../../../../apps/flows/ui/events/resources/sessions.resource.js';
import { flowsResource } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/flows/ui/modals/flows-sessions-modal.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/sessions-label-tracking.png';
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
        { locale: 'en', bundle: { ...previous, flows: flowsEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function modalRoot(): HTMLElement {
    const modal = document.querySelector('flows-sessions-modal');
    if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) {
        throw new Error('sessions modal required');
    }
    return modal;
}

describe('sessions label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        platformWs.request = (opts) => {
            if (opts.type === 'flows/sessions/list_requested') {
                return Promise.resolve({
                    items: [{
                        session_id: 'sess_support_1',
                        branch_id: 'default',
                        flow_id: 'support_desk',
                        last_activity: '2026-11-20T09:30:00.000Z',
                    }],
                    total: 1,
                    limit: 200,
                    offset: 0,
                });
            }
            if (opts.type === 'flows/flows/list_requested') {
                return Promise.resolve({
                    items: [{ flow_id: 'support_desk', name: 'Support desk' }],
                    total: 1,
                    limit: 200,
                    offset: 0,
                });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({ factories: [sessionsResource, flowsResource] });
        seedFlows();
        await loadTokens();
        await setViewport({ width: 1400, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('flows-sessions-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('колонки сессий стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="pad" style="display:none;padding:var(--space-3);"></span>
                <platform-modal-stack></platform-modal-stack>
            </div>
        `);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'flows.sessions',
            props: { flowId: 'support_desk', skipEnterMotion: true },
        });
        await elementUpdated(stage);
        seedFlows();
        await waitUntil(() => {
            const modal = document.querySelector('flows-sessions-modal');
            if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) return false;
            const title = modal.shadowRoot.querySelector('.modal-title');
            const text = modal.shadowRoot.textContent ?? '';
            return title instanceof HTMLElement
                && title.textContent === 'Sessions'
                && text.includes('Conversation')
                && text.includes('sess_support_1');
        }, 'sessions ready', { timeout: 4000 });

        const track = document.querySelector('#track');
        const pad = document.querySelector('#pad');
        const heading = modalRoot().shadowRoot?.querySelector('th');
        if (!(track instanceof HTMLElement) || !(pad instanceof HTMLElement) || !(heading instanceof HTMLElement)) {
            throw new Error('sessions heading required');
        }
        expect(getComputedStyle(heading).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);
        expect(getComputedStyle(heading).paddingTop).to.equal(getComputedStyle(pad).paddingTop);

        const panel = modalRoot().shadowRoot?.querySelector('.modal');
        const table = modalRoot().shadowRoot?.querySelector('table');
        if (!(panel instanceof HTMLElement) || !(table instanceof HTMLElement)) {
            throw new Error('sessions panel required');
        }
        const panelBox = panel.getBoundingClientRect();
        const tableBox = table.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: panelBox.x,
            y: panelBox.y,
            width: panelBox.width,
            height: Math.ceil(tableBox.bottom - panelBox.top + 16),
        });
    });

    it('на узком экране подписи строк стоят на общем трекинге', async () => {
        await setViewport({ width: 420, height: 1400 });
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="pad" style="display:block;padding-top:var(--space-2);"></span>
                <platform-modal-stack></platform-modal-stack>
            </div>
        `);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'flows.sessions',
            props: { flowId: 'support_desk', skipEnterMotion: true },
        });
        await elementUpdated(stage);
        seedFlows();
        await waitUntil(() => {
            const modal = document.querySelector('flows-sessions-modal');
            const text = modal instanceof HTMLElement ? modal.shadowRoot?.textContent ?? '' : '';
            return text.includes('sess_support_1') && text.includes('support_desk');
        }, 'narrow sessions ready', { timeout: 4000 });

        const track = document.querySelector('#track');
        const pad = document.querySelector('#pad');
        const cell = modalRoot().shadowRoot?.querySelector('td.flows-sessions-col-session');
        if (!(track instanceof HTMLElement) || !(pad instanceof HTMLElement) || !(cell instanceof HTMLElement)) {
            throw new Error('narrow session cell required');
        }
        const before = getComputedStyle(cell, '::before');
        expect(before.content).to.equal('"Conversation"');
        expect(before.letterSpacing).to.equal(getComputedStyle(track).letterSpacing);
        expect(getComputedStyle(cell).paddingTop).to.equal(getComputedStyle(pad).paddingTop);

        const row = cell.closest('tr');
        if (!(row instanceof HTMLElement)) throw new Error('narrow session row required');
        const box = row.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/sessions-narrow-label-tracking.png',
            x: Math.max(0, box.x - 16),
            y: Math.max(0, box.y - 16),
            width: box.width + 32,
            height: box.height + 32,
        });
    });
});
