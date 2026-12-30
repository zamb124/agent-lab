import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { CoreEvents } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/company-modal.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import platform from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };

const original = window.fetch;

describe('Сторона договора', function () {
    this.timeout(18000);
    afterEach(() => {
        window.fetch = original;
        document.querySelectorAll('company-modal').forEach(el => el.remove());
        fixtureCleanup();
    });

    it('различает личное использование, самозанятость, ИП и представителя по доверенности', async () => {
        const bus = await bootstrapLocalizedTestBus('platform', { factories: [] });
        await ensureTokensLoaded();
        const parties: unknown[] = [];
        let expired = true;
        window.fetch = async (input, init) => {
            const path = new URL(String(input), location.href).pathname;
            if (path.endsWith('/companies/check-slug')) return Response.json({ slug: 'mayak', available: true });
            if (path.endsWith('/companies/offer')) {
                if (init?.method === 'GET') return Response.json(null);
                const party = JSON.parse(String(init?.body)).party;
                parties.push(party);
                const business = party.kind === 'company';
                return Response.json({
                    offer_id: 'a'.repeat(32), digest: 'c'.repeat(64),
                    expires_at: new Date(Date.now() + (expired ? -1000 : 600000)).toISOString(),
                    text: 'Условия договора', action: platform.agreement.accept, adult_label: 'Мне исполнилось 18 лет',
                    authority_label: business ? platform.agreement.authority : '',
                });
            }
            if (path.endsWith('/companies')) throw new Error('Unexpected workspace creation');
            return original(input, init);
        };
        await setViewport({ width: 320, height: 736 });
        await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.company_create', props: {} });
        await waitUntil(() => Boolean(document.querySelector('company-modal')));
        const root = shadow(document.querySelector<HTMLElement>('company-modal')!);
        const submit = root.querySelector('[data-form-submit]')!.shadowRoot!.querySelector('button')!;
        const choose = (option: string) => root.querySelector<HTMLButtonElement>(`[data-option="${option}"]`)!.click();
        const change = (index: number, value: string | boolean) => {
            root.querySelectorAll('platform-field')[index]!.dispatchEvent(new CustomEvent('change', { detail: { value } }));
        };
        const shot = (name: string) => executeServerCommand('review-screenshot', { path: '/tmp/legal-' + name + '.png' });
        change(0, 'Маяк');
        choose('self_employed');
        await waitUntil(() => !submit.disabled);
        expect(root.querySelectorAll('platform-field').length).to.equal(2);
        await shot('self-employed');
        choose('entrepreneur');
        await waitUntil(() => submit.disabled);
        change(2, '1234567890');
        await waitUntil(() => root.querySelectorAll('platform-field')[2]?.getAttribute('maxlength') === '12');
        expect(submit.disabled).to.equal(true);
        change(2, '123456789012');
        change(3, 'ИП Тест');
        await waitUntil(() => !submit.disabled);
        await shot('entrepreneur');
        choose('company');
        await waitUntil(() => submit.disabled);
        choose('proxy');
        change(2, '1234567890');
        change(3, 'ООО «Маяк»');
        await waitUntil(() => !submit.disabled);
        await shot('proxy');
        submit.click();
        await waitUntil(() => root.querySelector('[data-form-submit]')?.textContent?.trim() === platform.agreement.retry);
        expect(root.querySelectorAll('.agreement platform-field').length).to.equal(0);
        await shot('expired');
        expired = false;
        submit.click();
        await waitUntil(() => submit.disabled && root.querySelector('.agreement') !== null &&
            root.querySelector('[data-form-submit]')?.textContent?.trim() === platform.agreement.accept);
        expect(parties).to.deep.equal(Array(2).fill({ kind: 'company', authority: 'proxy', inn: '1234567890', registered_name: 'ООО «Маяк»' }));
        change(1, true);
        expect(submit.disabled).to.equal(true);
        change(0, true);
        await waitUntil(() => !submit.disabled);
        await shot('proxy-terms');
        change(1, false);
        await waitUntil(() => submit.disabled);
    });
});
