/**
 * Карточка задачи на острове без своего поля: отступ как у page-header.
 */

import { fixture, fixtureCleanup, html, expect, nextFrame, waitUntil } from '../helpers/render.js';
import { workItem } from '../../helpers/work-item.js';
import { installFetchMock } from '../helpers/fake-fetch.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import worktrackerEn from '../../../../core/i18n/translations/en/worktracker.json' with { type: 'json' };
import {
    workItemsResource,
    workItemClaimOp,
    workItemCompleteOp,
    workItemCancelOp,
    workItemMoveOp,
    workItemAssignOp,
    workItemCommentOp,
    workItemCommentsListOp,
} from '../../../../core/frontend/static/lib/events/resources/work-items.resource.js';
import { boardsResource } from '../../../../apps/worktracker/ui/events/resources/boards.resource.js';
import { workQueuesResource } from '../../../../core/frontend/static/lib/events/resources/work-queues.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/worktracker/ui/pages/work-item-detail-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/work-item-detail-inset.png';
const TITLE = 'Договор';
const ITEM_ID = 'wi-1';
const realRequest = platformWs.request;

const ITEM = {
    ...workItem(ITEM_ID, TITLE),
    description: 'Срок и объём поставки',
    kind: 'generic',
    state: 'open',
    labels: [],
    due_date: null,
    attachments: [],
};

function seedWorktracker() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, platform: platformEn, worktracker: worktrackerEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'worktracker' },
        { source: 'system' },
    );
}

function titleEl(): HTMLElement | null {
    const header = document.querySelector('#header');
    if (!(header instanceof HTMLElement) || header.shadowRoot === null) return null;
    const title = header.shadowRoot.querySelector('.title');
    return title instanceof HTMLElement ? title : null;
}

function shellEl(): HTMLElement | null {
    const page = document.querySelector('worktracker-work-item-detail-page');
    if (!(page instanceof HTMLElement) || page.shadowRoot === null) return null;
    const shell = page.shadowRoot.querySelector('.shell');
    return shell instanceof HTMLElement ? shell : null;
}

describe('work item detail inset', function () {
    this.timeout(20_000);
    let api: ReturnType<typeof installFetchMock>;

    beforeEach(async () => {
        resetPlatformState();
        api = installFetchMock();
        api.respondJson('GET', '/api/team/members', { items: [] });
        setDefaultI18nNamespace('worktracker');
        platformWs.request = (opts) => {
            if (opts.type === 'worktracker/work_items/item_requested') {
                return Promise.resolve(ITEM);
            }
            if (opts.type.endsWith('list_requested') || opts.type.endsWith('comments_list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [
                workItemsResource,
                boardsResource,
                workQueuesResource,
                workItemClaimOp,
                workItemCompleteOp,
                workItemCancelOp,
                workItemMoveOp,
                workItemAssignOp,
                workItemCommentOp,
                workItemCommentsListOp,
            ],
        });
        seedWorktracker();
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        delete document.documentElement.dataset.theme;
        api.uninstall();
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    for (const width of [1280, 390]) it(`highlights a service event without a tool or chat at ${width}px`, async () => {
        await setViewport({width, height: 900});
        const page = await fixture<TestEl>(html`
            <worktracker-work-item-detail-page .workItemId=${ITEM_ID} style="display:block;height:100vh;">
            </worktracker-work-item-detail-page>
        `);
        const panel = () => page.shadowRoot?.querySelector('work-item-detail-editor')?.shadowRoot
            ?.querySelector('worktracker-detail-inspector')?.shadowRoot;
        const mobile = width === 390;
        await waitUntil(() => mobile ? !!page.shadowRoot?.querySelector('[icon="settings"]')
            : !!panel()?.querySelector('.state-dot[data-state="open"]'));
        const root = mobile ? page.shadowRoot! : panel()!;
        const marks = () => [...root.querySelectorAll<HTMLElement>('[data-remote-change]')];
        expect(marks()).to.have.length(0);
        const update = {
            work_item: {...ITEM, state: 'in_progress', updated_at: '2027-01-02T00:00:00Z',
                assignment: {assignee_kind: 'queue', work_queue_id: 'Поддержка'}},
        };
        const bus = getPlatformBus();
        bus.dispatch('worktracker/work_item/updated', update);
        await waitUntil(() => marks().length === (mobile ? 1 : 2), 'visible change indicators');
        const status = marks()[0]!;
        if (mobile) {
            expect(status.getAttribute('icon')).to.equal('settings');
        } else {
            expect(root.querySelector('.state-dot')?.getAttribute('data-state')).to.equal('in_progress');
            expect(root.querySelector('worktracker-assignee-picker')?.getAttribute('queue-label')).to.equal('Поддержка');
            const owner = marks()[1]!;
            const bounds = status.getBoundingClientRect();
            expect(owner.getBoundingClientRect().left).to.be.closeTo(bounds.left, 1);
            expect(owner.getBoundingClientRect().width).to.be.closeTo(bounds.width, 1);
        }
        bus.dispatch('worktracker/work_item/updated', update);
        await document.fonts.ready;
        for (const theme of ['light', 'dark']) {
            document.documentElement.dataset.theme = theme;
            await nextFrame();
            expect(marks()).to.have.length(mobile ? 1 : 2);
            for (const field of marks()) {
                const bounds = field.getBoundingClientRect();
                expect(bounds.width).to.be.greaterThan(0);
                expect(bounds.right).to.be.at.most(width + 1);
                expect(bounds.bottom).to.be.at.most(900);
                expect(getComputedStyle(field).backgroundColor).not.to.equal('rgba(0, 0, 0, 0)');
            }
            await executeServerCommand('review-screenshot', {path: `/tmp/task-fields-${width}-${theme}.png`});
        }
    });

    it('задача стоит с тем же отступом, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="island" style="display:block;width:420px;height:220px;">
                    <page-header id="header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="detail-island" padding="none" style="display:block;width:760px;height:520px;">
                    <worktracker-work-item-detail-page .workItemId=${ITEM_ID} style="display:block;height:100%;"></worktracker-work-item-detail-page>
                </platform-island>
            </div>
        `);
        seedWorktracker();
        await waitUntil(
            () => titleEl()?.textContent === TITLE && shellEl() !== null,
            'detail ready',
            { timeout: 4000 },
        );
        const shell = shellEl();
        const island = document.querySelector('#island');
        const detailIsland = document.querySelector('#detail-island');
        const header = titleEl();
        if (shell === null || !(island instanceof HTMLElement) || !(detailIsland instanceof HTMLElement) || header === null) {
            throw new Error('inset nodes required');
        }
        const shellPad = getComputedStyle(shell).paddingLeft;
        const islandContent = island.shadowRoot?.querySelector('.island-content');
        if (!(islandContent instanceof HTMLElement)) throw new Error('island content required');
        expect(shellPad).to.equal(getComputedStyle(islandContent).paddingLeft);
        expect(shellPad).to.not.equal('0px');
        const headerInset = Math.round(header.getBoundingClientRect().left - island.getBoundingClientRect().left);
        const detailInset = Math.round(shell.getBoundingClientRect().left + parseFloat(shellPad) - detailIsland.getBoundingClientRect().left);
        expect(detailInset).to.equal(headerInset);

        await waitUntil(() => shell.querySelector('work-item-detail-editor')?.shadowRoot
            ?.querySelector('worktracker-detail-content')?.shadowRoot?.querySelector('platform-markdown-editor')
            ?.shadowRoot?.querySelector('.cm-content')?.textContent?.includes(ITEM.description),
        'description ready', { timeout: 5000 });
        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });

        // Узкий остров при открытом сайдбаре на планшете.
        detailIsland.style.width = '468px';
        const editor = shell.querySelector('work-item-detail-editor')?.shadowRoot;
        const main = editor?.querySelector('.wt-page-main');
        const inspector = editor?.querySelector('.wt-inspector-sticky');
        if (!main || !inspector) throw new Error('task columns required');
        expect(main.getBoundingClientRect().width).to.be.greaterThan(360);
        expect(inspector.getBoundingClientRect().top).to.be.at.least(main.getBoundingClientRect().bottom);
        expect(inspector.getBoundingClientRect().width).to.equal(main.getBoundingClientRect().width);
    });
});
