import {setViewport} from '@web/test-runner-commands';
import '../../../../apps/worktracker/ui/components/worktracker-response-policy.js';
import {bootstrapLocalizedTestBus} from '../helpers/reset.js';
import {fixture, fixtureCleanup, html, expect, waitUntil} from '../helpers/render.js';
import {ensureTokensLoaded, shadow, type TestEl} from '../helpers/dom.js';
import {shot} from '../helpers/screenshot.js';

describe('Support schedule', () => {
    afterEach(fixtureCleanup);
    it('validates and sends the selected overnight shift on mobile', async () => {
        await bootstrapLocalizedTestBus('worktracker', {factories: []});
        await ensureTokensLoaded();
        await setViewport({width: 390, height: 1100});
        const queue = {work_queue_id: 'support', updated_at: '2026-11-01T10:00:00Z'};
        const changes: unknown[] = [];
        const target = await fixture<TestEl>(html`<worktracker-response-policy
            .queue=${queue} .members=${[]}
            @save=${(event: CustomEvent) => changes.push(event.detail)}></worktracker-response-policy>`);
        const root = shadow(target);
        root.querySelector('details')!.open = true;
        root.querySelector<HTMLElement>('platform-button')!.click();
        await waitUntil(() => root.querySelectorAll('platform-field').length === 6, 'shift inputs');
        const fields = root.querySelectorAll('platform-field');
        const set = (index: number, value: string) => fields[index]!.dispatchEvent(new CustomEvent('change', {detail: {value}}));
        set(0, '25:01');
        root.querySelector<HTMLElement>('.save')!.click();
        await waitUntil(() => !!root.querySelector('[role=alert]'), 'validation');
        expect(changes).to.have.length(0);
        set(0, '22:30');
        set(1, '04:00');
        set(2, 'Europe/Moscow');
        set(5, '2026-12-31');
        await target.updateComplete;
        root.querySelector<HTMLElement>('.save')!.click();
        expect(changes[0]).to.deep.include({starts: '22:30', ends: '04:00', enabled: true, days_off: ['2026-12-31']});
        expect(target.scrollWidth).to.be.at.most(target.clientWidth + 1);
        await shot(target, '/tmp/sync-support-duty.png');
    });
});
