/**
 * platform-user-chip: контракт user-id обязателен; интерактив открывает
 * platform.user_info; чужой user_id триггерит загрузку team.members.
 */

import { sendKeys } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import '@platform/lib/components/platform-user-chip.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { TEAM_EVENTS } from '@platform/lib/events/reducers/team.js';
import {
    workItemCountsOp,
    worktrackerWorkItemFactories,
} from '@platform/lib/events/resources/work-items.resource.js';
import { formStyles } from '@platform/lib/styles/shared/form.styles.js';
import { memberChoice, memberChoiceStyles } from '@platform/lib/components/member-choice.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

describe('platform-user-chip', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('не раскрывает идентификатор отсутствующего пользователя', async () => {
        const el = await fixture<TestEl>(html`<platform-user-chip user-id="private_member_123"></platform-user-chip>`);
        const unknown = qs(shadow(el), '.unknown');
        expect(unknown.textContent).not.to.include('private_');
        expect(unknown.getAttribute('title')).to.equal(null);
    });

    it('открывает профиль один раз при отпускании пробела и не загружает команду ради себя', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { id: 'self', name: 'Alex', raw: { user_id: 'self' } } });
        const events: string[] = [];
        bus.subscribeAny(event => { events.push(event.type); });
        const el = await fixture<TestEl>(html`<platform-user-chip user-id="self"></platform-user-chip>`);
        const button = qs(shadow(el), 'button');
        button.focus();
        try {
            await sendKeys({down:'Space'});
            expect(events).not.to.include(CoreEvents.UI_MODAL_OPEN);
        } finally {
            await sendKeys({up:'Space'});
        }
        expect(events.filter(type => type === CoreEvents.UI_MODAL_OPEN)).to.have.length(1);
        expect(events).not.to.include(TEAM_EVENTS.MEMBERS_LOAD_REQUESTED);
    });

    it('без user-id — _resolveUser бросает', async () => {
        const el = (document.createElement('platform-user-chip') as TestEl);
        document.body.appendChild(el);
        // _resolveUser требует hostConnected SelectController'а, поэтому
        // ждём первый цикл (даже если render внутри упадёт — мы это сразу
        // проверяем явным вызовом).
        try { await el.updateComplete; } catch { /* render error ожидаем */ }
        expect(() => el._resolveUser()).to.throw(/user-id/);
        el.remove();
    });

    it('size != sm|md — throw при updated', async () => {
        const el = (document.createElement('platform-user-chip') as TestEl);
        el.setAttribute('user-id', 'u1');
        document.body.appendChild(el);
        await el.updateComplete;
        let caught = null;
        try {
            el.size = 'xl';
            await el.updateComplete;
        } catch (e) {
            caught = e;
        }
        expect(caught).to.exist;
        el.remove();
    });

    it('диспатчит MEMBERS_LOAD_REQUESTED при первом монтировании если auth=authenticated и список пустой', async () => {
        // 1) auth.user_loaded — переводим в authenticated
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'self', name: 'me' } });
        const events: any[] = [];
        getPlatformBus().subscribeAny((e: any) => events.push(e));
        const el = await fixture<TestEl>(html`<platform-user-chip user-id="u1"></platform-user-chip>`);
        await elementUpdated(el);
        const req = events.find((e) => e.type === TEAM_EVENTS.MEMBERS_LOAD_REQUESTED);
        expect(req).to.exist;
    });

    it('клик по интерактивному чипу с найденным членом → openModal platform.user_info', async () => {
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'self', name: 'me' } });
        getPlatformBus().dispatch(TEAM_EVENTS.MEMBERS_LOADED, { items: [{ user_id: 'u1', name: 'Alice', email: 'a@b' }] });
        const events: any[] = [];
        getPlatformBus().subscribeAny((e: any) => events.push(e));
        const el = await fixture<TestEl>(html`<platform-user-chip user-id="u1"></platform-user-chip>`);
        await elementUpdated(el);
        el._onClick();
        const open = events.find((e) => e.type === CoreEvents.UI_MODAL_OPEN);
        expect(open).to.exist;
        expect(open.payload.kind).to.equal('platform.user_info');
        expect(open.payload.props.userId).to.equal('u1');
    });

    it('выбор участника по имени и с клавиатуры не открывает профиль', async () => {
        await ensureTokensLoaded();
        const member = { user_id: 'u1', name: 'Александра Сергеевна Максимова', email: 'alexandra@example.org' };
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'self', name: 'me' } });
        getPlatformBus().dispatch(TEAM_EVENTS.MEMBERS_LOADED, { items: [member] });
        const toggles: string[] = [];
        const list = await fixture<HTMLElement>(html`
            <div class="members-list" style="width: 220px">
                ${memberChoice(member, () => false, id => toggles.push(id))}
            </div>
        `);
        const style = document.createElement('style');
        style.textContent = [...formStyles, memberChoiceStyles].map(s => s.cssText).join('\n');
        list.append(style);
        const row = qs(list, '.member-row');
        const chip = shadow(qs(row, 'platform-user-chip'));
        const input = qs<HTMLInputElement>(row, 'input');
        expect(chip.querySelector('button')).to.equal(null);
        expect(getComputedStyle(row).borderRadius).to.equal('12px');
        expect(row.scrollWidth).to.be.at.most(row.clientWidth);
        for (const text of chip.querySelectorAll<HTMLElement>('.name, .email')) {
            expect(text.scrollWidth).to.be.at.most(text.clientWidth);
        }
        expect(input.getAttribute('aria-label')).to.equal(member.name);
        qs(chip, '.name').click();
        expect(input.checked).to.equal(true);
        input.focus();
        await sendKeys({ press: 'Space' });
        expect(input.checked).to.equal(false);
        await sendKeys({ press: 'Enter' });
        expect(input.checked).to.equal(true);
        expect(toggles).to.deep.equal(['u1', 'u1', 'u1']);
    });

    it('interactive=false → клик не открывает модалку', async () => {
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'self', name: 'me' } });
        getPlatformBus().dispatch(TEAM_EVENTS.MEMBERS_LOADED, { items: [{ user_id: 'u1', name: 'Alice' }] });
        const el = await fixture<TestEl>(html`<platform-user-chip user-id="u1" .interactive=${false}></platform-user-chip>`);
        await elementUpdated(el);
        const events: any[] = [];
        getPlatformBus().subscribeAny((e: any) => events.push(e));
        el._onClick();
        expect(events.find((e) => e.type === CoreEvents.UI_MODAL_OPEN)).to.be.undefined;
    });

    it('show-work-count для текущего пользователя показывает badge', async () => {
        resetPlatformState();
        for (const factory of worktrackerWorkItemFactories) {
            registerFactory(factory);
        }
        bootstrapTestBus({
            slices: {
                [workItemCountsOp.sliceKey]: workItemCountsOp.slice,
            },
        });
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'self', name: 'me', raw: { user_id: 'self' } } });
        getPlatformBus().dispatch(workItemCountsOp.events.SUCCEEDED, {
            result: { assigned_open_count: 2, queue_inbox_count: 1 },
        });
        const el = await fixture<TestEl>(html`<platform-user-chip user-id="self" show-work-count></platform-user-chip>`);
        await elementUpdated(el);
        const badge = qs(shadow(el), '.work-count');
        expect(badge).to.exist;
        expect(badge.textContent.trim()).to.equal('3');
        expect(badge.matches('a[href="/worktracker/inbox"]')).to.be.true;
        expect(badge.closest('button')).to.equal(null);
    });
});
