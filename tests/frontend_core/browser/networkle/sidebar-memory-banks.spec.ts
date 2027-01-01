import '../../../../apps/networkle/ui/components/networkle-memory-allowance.js';
/** The real sidebar and its catalog are exercised in test_networkle_memory_connect.py. */
import { expect, fixture, fixtureCleanup, html, nextFrame } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { qs, shadow } from '../helpers/dom.js';
import { memoryCurl, memorySearch, memoryToolCall } from '../../../../apps/networkle/ui/_helpers/memory-query.js';
import { NetworkleMemoryConnect } from '../../../../apps/networkle/ui/components/networkle-memory-connect.js';

describe('Memory connection', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: [] });
    });
    afterEach(() => {
        fixtureCleanup();
        resetPlatformState();
    });

    it('preserves quota units and handles exhausted and zero limits', async () => {
        const panel = await fixture(html`<networkle-memory-allowance .allowance=${{
            searches_used: 7, search_limit: 20, writes_used: 8, write_limit: 8,
            storage_used_bytes: 0, storage_limit_bytes: 0,
        }}></networkle-memory-allowance>`);
        const meters = shadow(panel).querySelectorAll('[role=meter]');
        expect(meters).to.have.length(3);
        expect(meters[0]!.getAttribute('aria-valuenow')).to.equal('7');
        expect(meters[0]!.getAttribute('aria-valuemax')).to.equal('20');
        expect(meters[1]!.getAttribute('data-tone')).to.equal('error');
        expect(meters[2]!.getAttribute('aria-valuenow')).to.equal('100');
    });

    it('uses the current destination, keeping the next bank separate from the publication', async () => {
        const panel = await fixture<NetworkleMemoryConnect>(html`<networkle-memory-connect bank="orders"></networkle-memory-connect>`);
        expect(panel).to.be.instanceOf(NetworkleMemoryConnect);
        const root = shadow(panel);
        qs(root, '[data-protocol="api"]').click();
        await nextFrame();
        const code = () => qs(shadow(qs(root, 'networkle-memory-code')), 'code').textContent;
        expect(code()).to.include('/memory/recall');
        expect(code()).to.include('"read_scope":"bank"');
        expect(code()).to.include('"namespace":"orders"');
        panel.removeAttribute('bank');
        panel.publication = { publication_id: 'ru-law', revision: 2 };
        await panel.updateComplete;
        expect(code()).to.include('/memory/read');
        expect(code()).to.include('"publication_id":"ru-law"');
        expect(code()).to.include('"revision":2');
        panel.publication = { publication_id: 'ru-law', revision: 3 };
        await panel.updateComplete;
        expect(code()).to.include('"revision":3');
        expect(code()).not.to.include('"revision":2');
        expect(code()).not.to.include('orders');
        expect(code()).not.to.include('"namespace"');
    });

    it('keeps request options in sync across agent previews, releases and HTTP commands', () => {
        const now = Date.UTC(2026, 2, 7);
        const agent = memorySearch({
            namespace: 'sales-team', capture_scope: 'user', recall_budget: 'wide', max_tokens: 300,
            freshness_days: 3, include_sources: false,
        }, 'dates', now);
        expect(agent.operation).to.equal('recall');
        expect(agent.payload).to.include({
            namespace: 'sales-team', read_scope: 'bank_and_personal', include_source: false,
            budget: 'wide', max_tokens: 300, query: 'dates',
        });
        const release = memorySearch({ publication_id: 'law', revision: 4 }, 'dates');
        for (const request of [agent, release]) {
            const body = memoryCurl(location.origin, request).split("--data '")[1]?.slice(0, -1);
            if (!body) throw new Error('missing search body');
            expect(JSON.parse(body)).to.deep.equal(request.payload);
            expect(JSON.parse(memoryToolCall(request))).to.deep.equal({
                name: request === agent ? 'networkle_memory_recall' : 'networkle_memory_read',
                arguments: request.payload,
            });
        }
        expect(Date.parse(String(agent.payload.occurred_start))).to.equal(Date.UTC(2026, 2, 4));
        expect(Date.parse(String(agent.payload.occurred_end))).to.equal(now);
        expect(memorySearch({ publication_id: 'law', revision: 4, read_scope: 'company' }, 'dates')).to.deep.equal({
            operation: 'read', payload: { publication_id: 'law', revision: 4, query: 'dates' },
        });
        expect(memorySearch({ namespace: 'team', capture_scope: 'user', read_scope: 'bank' }, 'dates').payload.read_scope).to.equal('bank');
        expect(() => memorySearch({}, 'dates')).to.throw();
    });

    it('retains Unicode, apostrophes and line breaks within a single JSON argument', () => {
        const query = "Где заказ O'Neil?\nОтгрузка";
        const command = memoryCurl(location.origin, memorySearch({ namespace: 'orders' }, query));
        const body = command.split("--data '")[1]?.slice(0, -1);
        if (!body) throw new Error('missing data');
        expect(body).not.to.include("'");
        expect(JSON.parse(body)).to.deep.equal({ namespace: 'orders', query, read_scope: 'bank', include_source: true });
        expect(() => memorySearch({ namespace: 'one', publication_id: 'two' }, query)).to.throw();
    });
});
