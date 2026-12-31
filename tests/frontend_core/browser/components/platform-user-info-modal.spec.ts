/**
 * platform-user-info-modal: бейдж/секция flow-сотрудника, редактор, кураторы, act-as.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { syncDirectOp } from '@platform/lib/events/resources/sync-direct.resource.js';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { TEAM_EVENTS } from '@platform/lib/events/reducers/team.js';
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import '@platform/lib/components/platform-user-info-modal.js';
import {q, qs, shadow, type TestEl} from '../helpers/dom.js';

const EMPLOYEE = {
    user_id: 'flow_employee_test_flow',
    name: 'AI Worker',
    email: 'ai@example.com',
    roles: ['member'],
    is_flow_employee: true,
    flow_id: 'test_flow',
    curator_user_ids: ['curator_1'],
};

function seedPlatformTranslations() {
    const bus = getPlatformBus();
    const prevEn = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...prevEn, platform: platformEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: null },
        { source: 'system' },
    );
}

function seedAuthUser({
    userId = 'admin_1',
    roles = ['owner', 'admin'],
    canAdmin = true,
} = {}) {
    getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
        user: {
            user_id: userId,
            company_id: 'system',
            name: 'Admin',
            roles,
            canAdmin,
            raw: {
                user_id: userId,
                roles,
                emails: ['admin@example.com'],
                can_admin: canAdmin,
            },
        },
    });
}

function seedTeamMembers(items: any) {
    getPlatformBus().dispatch(TEAM_EVENTS.MEMBERS_LOADED, { items });
}

async function mountOtherUserModal(userId: any) {
    const el = await fixture<TestEl>(html`
        <platform-user-info-modal user-id=${userId} .open=${true}></platform-user-info-modal>
    `);
    await elementUpdated(el);
    return el;
}

function footerText(el: any) {
    const footer = qs(shadow(el), '.modal-footer, .actions');
    return footer ? footer.textContent : '';
}

describe('platform-user-info-modal flow employee', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({factories: [syncDirectOp, channelsResource]});
        setDefaultI18nNamespace('platform');
        seedPlatformTranslations();
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('opens only the requested direct chat, rejects mismatches and ignores late replies after a company switch', async () => {
        seedAuthUser();
        seedTeamMembers([{user_id: 'lead', name: 'Team Lead', roles: ['member']}]);
        const el = await mountOtherUserModal('lead');
        const button = [...shadow(el).querySelectorAll('platform-button')]
            .find(node => node.textContent?.trim() === 'Message in Sync') as HTMLElement;
        const bus = getPlatformBus();
        const routes: unknown[] = [];
        const errors: unknown[] = [];
        const stop = bus.subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, e => routes.push(e.payload));
        const stopErrors = bus.subscribeType(CoreEvents.UI_TOAST_SHOW, e => errors.push(e.payload));
        const original = platformWs.request;
        const requests: unknown[] = [];
        const pending: Array<(value: unknown) => void> = [];
        platformWs.request = ({type, payload}) => {
            if (type !== 'sync/channels/create_requested') return Promise.resolve({items: [], total: 0, offset: 0, limit: 30});
            requests.push(payload);
            return new Promise(resolve => pending.push(resolve));
        };
        try {
            button.click();
            button.click();
            await waitUntil(() => pending.length === 1);
            expect(requests).to.deep.equal([{type: 'direct', member_ids: ['lead']}]);
            pending.shift()!({type: 'direct', channel_id: 'wrong', peer: {user_id: 'other'}});
            await waitUntil(() => errors.length > 0);
            expect(routes).to.be.empty;
            await elementUpdated(el);
            button.click();
            await waitUntil(() => pending.length === 1);
            bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'admin_1', company_id: 'customer'}});
            pending.shift()!({type: 'direct', channel_id: 'private', peer: {user_id: 'lead'}});
            await waitUntil(() => !syncDirectOp.selectors.slice(bus.getState()).busy);
            await elementUpdated(el);
            expect(routes).to.be.empty;
        } finally {
            platformWs.request = original;
            stop();
            stopErrors();
        }
    });

    it('показывает бейдж и секцию AI-сотрудника с ссылкой на редактор', async () => {
        seedAuthUser();
        seedTeamMembers([EMPLOYEE]);
        const el = await mountOtherUserModal(EMPLOYEE.user_id);

        const badge = qs(shadow(el), '.role-chip');
        expect(badge).to.exist;
        expect(badge.textContent).to.include('AI employee');

        const section = qs(shadow(el), '.channels-section');
        expect(section).to.exist;
        expect(section.textContent).to.include('AI employee');

        const editorLink = qs(section!, 'a[href="/flows/editor/test_flow"]');
        expect(editorLink).to.exist;
    });

    it('рендерит чипы кураторов в секции сотрудника', async () => {
        seedAuthUser();
        seedTeamMembers([EMPLOYEE]);
        const el = await mountOtherUserModal(EMPLOYEE.user_id);

        const curatorChip = qs(shadow(el), 'platform-user-chip[user-id="curator_1"]');
        expect(curatorChip).to.exist;
    });

    it('_canActAs: admin видит кнопку act-as', async () => {
        seedAuthUser({ userId: 'admin_1', roles: ['admin'], canAdmin: true });
        seedTeamMembers([EMPLOYEE]);
        const el = await mountOtherUserModal(EMPLOYEE.user_id);

        expect(el._canActAs(el._resolveUser().user)).to.be.true;
        expect(footerText(el)).to.include('Act as employee');
    });

    it('_canActAs: куратор видит act-as', async () => {
        seedAuthUser({ userId: 'curator_1', roles: ['member'], canAdmin: false });
        seedTeamMembers([EMPLOYEE]);
        const el = await mountOtherUserModal(EMPLOYEE.user_id);

        expect(el._canActAs(el._resolveUser().user)).to.be.true;
        expect(footerText(el)).to.include('Act as employee');
    });

    it('_canActAs: обычный member без кураторства не видит act-as', async () => {
        seedAuthUser({ userId: 'member_2', roles: ['member'], canAdmin: false });
        seedTeamMembers([EMPLOYEE]);
        const el = await mountOtherUserModal(EMPLOYEE.user_id);

        expect(el._canActAs(el._resolveUser().user)).to.be.false;
        expect(footerText(el)).to.not.include('Act as employee');
    });

    it('обычный участник без is_flow_employee не показывает бейдж и секцию', async () => {
        seedAuthUser();
        seedTeamMembers([{
            user_id: 'human_1',
            name: 'Human',
            email: 'human@example.com',
            roles: ['member'],
            is_flow_employee: false,
        }]);
        const el = await mountOtherUserModal('human_1');

        const body = shadow(el).textContent;
        expect(body).to.not.include('flow_employee_open_editor');
        expect(q(shadow(el), '.channels-section')).to.be.null;
    });
});
