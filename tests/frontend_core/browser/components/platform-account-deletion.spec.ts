import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';
import { accountDeletionOp } from '@platform/lib/events/resources/account-deletion.resource.js';
import '@platform/lib/components/platform-account-deletion.js';

describe('platform-account-deletion', function () {
    this.timeout(30_000);
    let original: typeof window.fetch;

    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: [accountDeletionOp] });
        original = window.fetch;
    });

    afterEach(() => { window.fetch = original; });

    it('keeps consent and a delayed receipt scoped to the submitted address', async () => {
        let release!: (response: Response) => void;
        const reply = new Promise<Response>(resolve => { release = resolve; });
        let calls = 0;
        window.fetch = (url, init) => {
            if (!String(url).endsWith('/frontend/api/public/account-deletion')) return original(url, init);
            calls++;
            return reply;
        };
        const host = await fixture<TestEl>(html`<platform-account-deletion .email=${'first@example.org'}></platform-account-deletion>`);
        const root = shadow(host);
        qs(root, 'summary').click();
        const consent = qs(root, 'platform-field[type="boolean"]');
        const button = qs(root, 'platform-button');
        qs(shadow(consent), '.bool-row').click();
        await waitUntil(() => !button.disabled);
        button.click();
        button.click();
        await waitUntil(() => calls === 1 && button.loading);
        host.email = 'next@example.org';
        await elementUpdated(host);
        const delivered = new Promise<void>(resolve => {
            const stop = getPlatformBus().subscribeType(accountDeletionOp.events.SUCCEEDED, () => {
                stop();
                resolve();
            });
        });
        release(Response.json({ accepted: true }, { status: 202 }));
        await delivered;
        await elementUpdated(host);
        expect(calls).to.equal(1);
        expect(root.querySelector('[role="status"]')).to.equal(null);
        expect(consent.value).to.equal(false);
        expect(button.disabled).to.be.true;
        expect(qs(root, 'platform-field[type="string"]').value).to.equal(host.email);
    });

    it('explains throttling without leaking the server message, then allows an explicit retry', async () => {
        let calls = 0;
        window.fetch = async (url, init) => {
            if (!String(url).endsWith('/frontend/api/public/account-deletion')) return original(url, init);
            return ++calls === 1 ? Response.json({ detail: 'private message' }, { status: 429 })
                : Response.json({ accepted: true }, { status: 202 });
        };
        const host = await fixture<TestEl>(html`<platform-account-deletion .email=${'test@example.org'}></platform-account-deletion>`);
        const root = shadow(host);
        qs(root, 'summary').click();
        qs(shadow(qs(root, 'platform-field[type="boolean"]')), '.bool-row').click();
        const button = qs(root, 'platform-button');
        await waitUntil(() => !button.disabled);
        button.click();
        await waitUntil(() => root.querySelector('[role="alert"]'));
        const alert = qs(root, '[role="alert"]');
        expect(alert.textContent).to.equal(host.t('account_deletion.rate_limited'));
        expect(alert.textContent).not.to.contain('private message');
        expect(calls).to.equal(1);
        button.click();
        await waitUntil(() => root.querySelector('[role="status"]'));
        expect(calls).to.equal(2);
        expect(root.querySelector('form')).to.equal(null);
    });

    for (const email of ['', 'test@example.org']) {
        it(email ? 'profile requires confirmation and checks the receipt' : 'public form validates contact before submitting', async () => {
            const requests: unknown[] = [];
            window.fetch = async (url, init) => {
                if (!String(url).endsWith('/frontend/api/public/account-deletion')) return original(url, init);
                requests.push(JSON.parse(String(init?.body)));
                return Response.json({ accepted: requests.length > 1 }, { status: 202 });
            };
            const host = await fixture<TestEl>(html`<platform-account-deletion .email=${email}></platform-account-deletion>`);
            const root = shadow(host);
            qs(root, 'summary').click();
            const button = qs(root, 'platform-button');
            expect(button.disabled).to.equal(true);
            qs(shadow(qs(root, 'platform-field[type="boolean"]')), '.bool-row').click();
            await elementUpdated(host);
            expect(button.disabled).to.equal(false);
            button.click();
            if (!email) {
                const field = shadow(qs(root, 'platform-field[type="string"]'));
                const input = qs(shadow(qs(field, 'platform-field-string')), 'input');
                await waitUntil(() => input.getAttribute('aria-invalid') === 'true');
                expect(qs(shadow(qs(field, 'platform-field-shell')), '[role="alert"]').textContent)
                    .to.equal(host.t('account_deletion.invalid'));
                expect(requests).to.have.length(0);
                return;
            }
            await waitUntil(() => root.querySelector('[role="alert"]') !== null);
            expect(requests).to.deep.equal([{ email, confirm: true }]);
            button.click();
            await waitUntil(() => root.querySelector('[role="status"]') !== null);
            expect(root.querySelector('form')).to.equal(null);
            expect(requests).to.have.length(2);
        });
    }
});
