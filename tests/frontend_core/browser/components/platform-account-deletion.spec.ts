import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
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
            await waitUntil(() => root.querySelector('[role="alert"]') !== null);
            if (!email) {
                expect(requests).to.have.length(0);
                return;
            }
            expect(requests).to.deep.equal([{ email, confirm: true }]);
            button.click();
            await waitUntil(() => root.querySelector('[role="status"]') !== null);
            expect(root.querySelector('form')).to.equal(null);
            expect(requests).to.have.length(2);
        });
    }
});
