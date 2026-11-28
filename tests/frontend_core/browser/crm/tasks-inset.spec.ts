/**
 * Список задач CRM не добавляет второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, createAsyncOp, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import { workItemsResource } from '../../../../core/frontend/static/lib/events/resources/work-items.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/crm/ui/pages/tasks-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/crm-tasks-inset.png';
const TITLE = 'Tasks';
const realRequest = platformWs.request;

const activityTaskCreateOp = createAsyncOp({
    name: 'crm/activity_task_create',
    successToastKey: 'crm:toast.activity_task_created',
    errorToastKey: 'crm:toast.activity_task_create_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'crm/activity_tasks/create_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/activity-tasks' },
    request: async () => {
        throw new Error('create is not part of this test');
    },
});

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

function seedCrm() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
        { source: 'system' },
    );
}

function headerTitle(hostSelector: string): HTMLElement | null {
    const host = document.querySelector(hostSelector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) return null;
    const header = hostSelector === '#ref-header'
        ? host
        : host.shadowRoot.querySelector('page-header');
    if (!(header instanceof HTMLElement) || header.shadowRoot === null) return null;
    const title = header.shadowRoot.querySelector('.title');
    return title instanceof HTMLElement ? title : null;
}

function inset(title: HTMLElement, islandSelector: string): number {
    const island = document.querySelector(islandSelector);
    if (!(island instanceof HTMLElement)) throw new Error(`${islandSelector} required`);
    return Math.round(title.getBoundingClientRect().left - island.getBoundingClientRect().left);
}

describe('crm tasks inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = (opts) => {
            if (opts.type.endsWith('list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({ factories: [workItemsResource, activityTaskCreateOp] });
        seedCrm();
        await loadTokens();
        await setViewport({ width: 1400, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('задачи начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:520px;height:280px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="tasks-island" style="display:block;width:520px;height:440px;">
                    <crm-tasks-page style="display:block;height:100%;"></crm-tasks-page>
                </platform-island>
            </div>
        `);
        seedCrm();
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('crm-tasks-page')?.textContent === TITLE,
            'tasks title ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const tasks = headerTitle('crm-tasks-page');
        if (reference === null || tasks === null) throw new Error('titles required');
        expect(inset(tasks, '#tasks-island')).to.equal(inset(reference, '#ref'));
        expect(inset(tasks, '#tasks-island')).to.be.greaterThan(0);

        const page = document.querySelector('crm-tasks-page');
        const sheet = page instanceof HTMLElement ? page.shadowRoot?.querySelector('.page') : null;
        if (!(sheet instanceof HTMLElement)) throw new Error('tasks page required');
        expect(getComputedStyle(sheet).paddingLeft).to.equal('0px');

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
