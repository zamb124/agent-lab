import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/platform-modal-stack.js';
import form_modal from '../../../../core/i18n/translations/ru/form_modal.json' with { type: 'json' };
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { ledgerSearchOp, ledgerReconcileOp } from '../../../../apps/frontend/ui/events/resources/payment-ledger.resource.js';
import { billingTopupOp, billingTopupQuoteOp } from '../../../../apps/frontend/ui/events/resources/billing.resource.js';
import '../../../../apps/frontend/ui/modals/topup-modal.js';
import '../../../../apps/frontend/ui/pages/admin/payment-ledger.js';
import frontend from '../../../../core/i18n/translations/ru/frontend.json' with { type: 'json' };
import platform from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };

const original = window.fetch;
const number = 'LX-0123456789ABCDEF0123456789ABCDEF';
async function setup() {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus({ factories: [billingTopupQuoteOp, billingTopupOp, ledgerSearchOp, ledgerReconcileOp] });
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        await waitUntil(() => !bus.getState().i18n.loading);
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { platform, frontend, form_modal } }, { source: 'system' });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'frontend' }, { source: 'system' });
        return bus;
}


describe('Пополнение баланса', function () {
    this.timeout(15000);
    afterEach(() => {
        window.fetch = original;
        history.replaceState(null, '', location.pathname + location.search);
        fixtureCleanup();
    });

    for (const invoice of [true, false]) {
        it('предлагает личную помощь без передачи данных при отказе · ' + (invoice ? 'счёт' : 'карта'), async () => {
            const bus = await setup();
            let calls = 0;
            window.fetch = async (input, init) => {
                if (new URL(String(input), location.href).pathname !== '/frontend/api/billing/topup/quote') {
                    return original(input, init);
                }
                calls++;
                return Response.json({detail:'Private invoice ' + number}, {status:503});
            };
            await setViewport({width:320,height:736});
            await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            bus.dispatch(CoreEvents.UI_MODAL_OPEN, {kind:'frontend.billing_topup', props:{invoice,card:!invoice}});
            await waitUntil(() => Boolean(document.querySelector('frontend-topup-modal')));
            const root = shadow(document.querySelector<HTMLElement>('frontend-topup-modal')!);
            const support = () => root.querySelector<HTMLAnchorElement>('a[href*="/sync/support"]');
            await waitUntil(() => !!root.querySelector('[data-form-submit]')?.shadowRoot?.querySelector('button'));
            expect(support()).to.be.null;
            root.querySelector('[data-form-submit]')!.shadowRoot!.querySelector('button')!.click();
            await waitUntil(() => !!support());
            expect(support()?.search).to.equal('?from=frontend&topic=topup&private=1');
            expect(support()?.href).not.to.contain(number);
            expect(root.textContent).not.to.contain(number);
            expect(root.querySelector('[role=alert]')?.textContent?.trim()).to.equal(
                invoice ? frontend.topup_modal.invoice_unavailable : frontend.topup_modal.unavailable,
            );
            await executeServerCommand('review-screenshot', {
                path: invoice ? '/tmp/legal-invoice-error.png' : '/tmp/legal-topup-error.png',
            });
            root.querySelector('.presets platform-button')!.shadowRoot!.querySelector('button')!.click();
            await waitUntil(() => !support());
            expect(calls).to.equal(1);
        });
    }

    it('показывает условия до перехода в банк и исключает повторное использование старой суммы', async () => {
        const bus = await setup();
        const payments: unknown[] = [];
        const quotes: number[] = [];
        window.fetch = async (input, init) => {
            const path = new URL(String(input), location.href).pathname;
            if (path === '/frontend/api/billing/topup/quote') {
                const amount = JSON.parse(String(init?.body)).amount;
                quotes.push(amount);
                return Response.json({
                    quote_id: String(amount), digest: 'c'.repeat(64),
                    expires_at: new Date(Date.now() + 300000).toISOString(),
                    text: platform.agreement.topup.replace('{company}', 'Мастерская')
                        .replace('{seller}', 'ООО «Пример»').replace('{amount}', String(amount)),
                    action: platform.agreement.pay.replace('{amount}', String(amount)),
                });
            }
            if (path === '/frontend/api/billing/topup') {
                payments.push(JSON.parse(String(init?.body)));
                return Response.json({ payment_url: '#test-checkout' });
            }
            return original(input, init);
        };
        await setViewport({ width: 320, height: 736 });
        await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'frontend.billing_topup', props: {} });
        await waitUntil(() => Boolean(document.querySelector('frontend-topup-modal')));
        const modal = document.querySelector<HTMLElement>('frontend-topup-modal')!;
        const root = shadow(modal);
        const click = (selector: string) => {
            const host = root.querySelector(selector);
            const button = host?.shadowRoot?.querySelector('button');
            if (!button || button.disabled) throw new Error('Expected enabled button ' + selector);
            button.click();
        };
        const submit = '[data-form-submit]';
        await waitUntil(() => Boolean(root.querySelector('.presets platform-button')));
        expect(root.querySelector('.form-footer platform-button[variant=ghost]')?.textContent?.trim()).to.equal(form_modal.cancel);
        await executeServerCommand('review-screenshot', { path: '/tmp/legal-topup-amount.png' });
        click(submit);
        await waitUntil(() => root.querySelector('.review')?.textContent?.includes('100\u00a0₽') === true);
        expect(payments).to.deep.equal([]);
        root.querySelector<HTMLButtonElement>('.review button')!.click();
        await waitUntil(() => Boolean(root.querySelector('.presets platform-button')));
        click('.presets platform-button:nth-child(2)');
        await waitUntil(() => root.querySelector('.presets platform-button:nth-child(2)')?.getAttribute('variant') === 'primary');
        click(submit);
        await waitUntil(() => root.querySelector('.review')?.textContent?.includes('500\u00a0₽') === true);
        expect(quotes).to.deep.equal([100, 500]);
        expect(payments).to.deep.equal([]);
        await executeServerCommand('review-screenshot', { path: '/tmp/legal-topup-confirm.png' });
        click(submit);
        await waitUntil(() => location.hash === '#test-checkout');
        expect(payments).to.deep.equal([{ quote_id: '500', method: 'card', amount: 500, digest: 'c'.repeat(64), confirmed: true }]);
    });

    for (const retry of [false, true]) {
        it(retry ? 'сбой ответа и повтор после зачисления не предлагают платить снова'
            : 'компания выбирает счёт и скачивает PDF без перехода на сайт банка', async () => {
            const bus = await setup();
            const calls: unknown[] = [];
            window.fetch = async (input, init) => {
                const path = new URL(String(input), location.href).pathname;
                if (path === '/frontend/api/billing/topup/quote') {
                    calls.push(JSON.parse(String(init?.body)));
                    return Response.json({
                        quote_id: number.slice(3).toLowerCase(), digest: 'c'.repeat(64),
                        expires_at: new Date(Date.now() + 300000).toISOString(),
                        text: platform.agreement.invoice.replace('{company}', 'Северный сад').replace('{amount}', '10\u00a0900,00')
                            .replace('{seller}', 'ООО «ЛАЙНЕКС»').replace('{buyer}', 'ООО «Северный сад»').replace('{inn}', '0000000000'),
                        action: platform.agreement.issue.replace('{amount}', '10\u00a0900,00'),
                    });
                }
                if (path === '/frontend/api/billing/topup') {
                    calls.push(JSON.parse(String(init?.body)));
                    if (retry && calls.length === 2) return Response.json({}, {status: 504});
                    return Response.json({
                        transaction_id: number, provider: 'invoice', amount:10900, status:retry ? 'success' : 'pending',
                        payment_purpose:retry ? null : 'Оплата по счету '+number+' за услуги платформы. Без НДС',
                        payment_url:'/frontend/api/billing/invoices/'+number,
                    });
                }
                return original(input, init);
            };
            await setViewport({width:390, height:844});
            await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            bus.dispatch(CoreEvents.UI_MODAL_OPEN, {kind:'frontend.billing_topup', props:{invoice:true,card:true}});
            await waitUntil(() => !!document.querySelector('frontend-topup-modal'));
            const root = shadow(document.querySelector<HTMLElement>('frontend-topup-modal')!);
            await waitUntil(() => !!root.querySelector('[aria-pressed=true]'));
            const submit = () => root.querySelector('[data-form-submit]')?.shadowRoot?.querySelector('button')?.click();
            const shot = (phase:string) => executeServerCommand('review-screenshot', {path:'/tmp/legal-invoice-'+phase+'.png'});
            root.querySelector('platform-field')!.dispatchEvent(new CustomEvent('change', {detail:{value:10900}}));
            await waitUntil(() => root.querySelector<{value:number} & HTMLElement>('platform-field')?.value === 10900);
            if (!retry) await shot('method');
            submit();
            await waitUntil(() => !!root.querySelector('.review'));
            expect(calls).to.deep.equal([{amount:10900, method:'invoice'}]);
            if (!retry) await shot('review');
            submit();
            if (retry) {
                await waitUntil(() => !!root.querySelector('[role=alert]'));
                expect(root.querySelector('[role=alert]')?.textContent?.trim()).to.equal(frontend.topup_modal.invoice_pending);
                expect(root.querySelector('a[download]')).to.be.null;
                await shot('retry');
                submit();
            }
            await waitUntil(() => !!root.querySelector('a[download]'));
            expect(root.querySelector('a[download]')?.getAttribute('href')).to.equal('/frontend/api/billing/invoices/'+number);
            expect(calls.length).to.equal(retry ? 3 : 2);
            if (retry) {
                expect(calls[2]).to.deep.equal(calls[1]);
                expect(root.querySelector('.issued button')).to.be.null;
                expect(root.querySelector('.issued')?.textContent).to.contain(frontend.topup_modal.paid_hint);
                await shot('paid');
            } else {
                expect(root.querySelector('.issued button')?.textContent?.trim()).to.equal(frontend.topup_modal.copy_purpose);
                await shot('ready');
                await setViewport({width:320,height:736});
                await shot('narrow');
                const panel = root.querySelector<HTMLElement>('.issued')!;
                expect(panel.scrollWidth).to.be.at.most(panel.clientWidth);
                for (const action of panel.querySelectorAll('button,a')) {
                    const box = action.getBoundingClientRect();
                    expect(box.left).to.be.at.least(0);
                    expect(box.right).to.be.at.most(320);
                    expect(box.height).to.be.at.least(44);
                }
            }
        });
    }

    it('единая история показывает карту и счёт, сверка привязана к выбранной строке', async () => {
        await setup();
        let confirmed = false;
        const calls: unknown[] = [];
        const path = '/frontend/api/platform-billing/transactions';
        window.fetch = async (input,init) => {
            const url = new URL(String(input),location.href);
            if (url.pathname === path+'/reconcile') {
                calls.push(JSON.parse(String(init?.body)));
                confirmed = true;
                return Response.json({applied:true});
            }
            if (url.pathname === path) {
                const row = {company_name:'Северный сад',company_id:'demo',transaction_id:number,amount:10900,
                    provider:'invoice',status:confirmed?'success':'pending',operation:confirmed?'BANK-01425':null,
                    created_at:'2026-12-30T10:17:00Z',completed_at:confirmed?'2026-12-30T11:10:00Z':null};
                return Response.json({total:2,items:[row,{...row,company_name:'Студия Маяк',amount:2500,
                    provider:'tinkoff',status:'success',transaction_id:'demo:91a7',operation:'921215',
                    completed_at:'2026-12-30T10:25:00Z'}]});
            }
            return original(input,init);
        };
        await setViewport({width:1320,height:840});
        const host = await fixture<TestEl>(html`<frontend-payment-ledger style="padding:20px"></frontend-payment-ledger>`);
        const root = shadow(host);
        const shot = (phase:string) => executeServerCommand('review-screenshot', {path:'/tmp/legal-ledger-'+phase+'.png'});
        await waitUntil(() => root.querySelectorAll('article').length===2);
        expect(root.querySelectorAll('.actions button').length).to.equal(1);
        await shot('all');
        root.querySelector<HTMLButtonElement>('.actions button')!.click();
        await waitUntil(() => !!root.querySelector('.match'));
        const credit = root.querySelector<HTMLButtonElement>('.match button[type=submit]')!;
        expect(credit.disabled).to.equal(true);
        const fill = (index:number,value:string|number|boolean) => root.querySelectorAll('.match platform-field')[index]!
            .dispatchEvent(new CustomEvent('change',{detail:{value}}));
        fill(0,number); fill(1,'BANK-01425'); fill(2,'0000000000'); fill(3,10900.01); fill(4,true);
        await waitUntil(() => !!root.querySelector('[role=alert]'));
        expect(credit.disabled).to.equal(true);
        fill(3,10900);
        await waitUntil(() => !root.querySelector('[role=alert]'));
        expect(credit.disabled).to.equal(true);
        fill(4,true);
        await waitUntil(() => !credit.disabled);
        await shot('match');
        await setViewport({width:320,height:960});
        await waitUntil(() => host.scrollWidth <= host.clientWidth + 1);
        root.querySelector('.match')!.scrollIntoView({block:'center'});
        await shot('phone');
        credit.click();
        await waitUntil(() => root.querySelectorAll('.success').length===2);
        expect(calls).to.deep.equal([{ number, reference:number, payer_inn:'0000000000', amount:10900,operation:'BANK-01425',confirmed:true }]);
        expect(root.querySelector('.match')).to.equal(null);
        await shot('paid');
    });
});
