import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { shadow, type TestEl } from '../helpers/dom.js';
import { setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/agreement-archive.js';

const copy = (i: number, actor = 'owner') => ({
    record: JSON.stringify({
        id: 'accepted:' + i, subject: 'company', actor, purpose: 'accepted',
        recorded_at: '2026-09-01T10:12:53Z', host: 'example.org', data: { received_at: '2026-09-01T10:12:52Z' },
    }),
    sha256: 'a'.repeat(64),
    original: JSON.stringify({ actor, id: String(i), subject: 'company', host: 'example.org', data: {
        scope: { workspace: 'Workspace ' + i },
        presentation: { text: 'Original terms ' + i + ' <img src=x>', action: 'Accept' },
    } }),
});

describe('platform-agreement-archive', function () {
    this.timeout(20_000);
    const original = window.fetch;
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [] });
        await setViewport({ width: 320, height: 780 });
    });
    afterEach(() => { window.fetch = original; });

    it('withholds both downloads if the original belongs to a different person', async () => {
        window.fetch = async (input, init) => new URL(String(input), location.href).pathname.endsWith('/companies/documents')
            ? Response.json([{ ...copy(0), original: copy(0, 'another').original }]) : original(input, init);
        const host = await fixture<TestEl>(html`<platform-agreement-archive .actor=${'owner'} .locale=${'ru'}></platform-agreement-archive>`);
        const root = shadow(host);
        root.querySelector<HTMLElement>('summary')!.click();
        await waitUntil(() => Boolean(root.querySelector('[role=alert]')));
        expect(root.querySelector('a[download], .save, .entry')).to.equal(null);
        expect(root.textContent).not.to.include('Original terms');
    });

    it('shows only this actor, escapes the edition and retrieves the next page on demand', async () => {
        const offsets: number[] = [];
        window.fetch = async (input, init) => {
            const url = new URL(String(input), location.href);
            if (!url.pathname.endsWith('/companies/documents')) return original(input, init);
            const offset = Number(url.searchParams.get('offset'));
            offsets.push(offset);
            return Response.json(Array.from({ length: 6 - offset }, (_, i) => copy(offset + i)));
        };
        const host = await fixture<TestEl>(html`<platform-agreement-archive .actor=${'owner'} .locale=${'en'}></platform-agreement-archive>`);
        const root = shadow(host);
        expect(offsets.length).to.equal(0);
        root.querySelector<HTMLElement>('summary')!.click();
        await waitUntil(() => root.querySelectorAll('.entry').length === 5);
        root.querySelector<HTMLElement>('.entry summary')!.click();
        expect(root.querySelector('.agreement-text')?.textContent).to.include('Original terms 0');
        expect(root.querySelector('img')).to.equal(null);
        const pdf = root.querySelector<HTMLAnchorElement>('.entry a[download]')!;
        expect(new URL(pdf.href).searchParams.get('receipt')).to.equal('accepted:0');
        expect(new URL(pdf.href).origin).to.equal(location.origin);
        expect(root.querySelector('time')?.dateTime).to.equal('2026-09-01T10:12:52Z');
        expect(root.querySelector<HTMLDetailsElement>('.proof')!.open).to.equal(false);
        root.querySelector<HTMLElement>('.proof summary')!.click();
        expect(root.querySelector('code')?.textContent).to.include('a'.repeat(64));
        expect(host.scrollWidth).to.be.at.most(host.clientWidth + 1);
        root.querySelector<HTMLButtonElement>('nav button')!.click();
        await waitUntil(() => root.querySelectorAll('.entry').length === 1);
        expect(root.querySelector('.entry')?.textContent).to.include('Workspace 5');
        expect(offsets).to.deep.equal([0, 5]);
        host.actor = 'other';
        await elementUpdated(host);
        expect(root.querySelector('.entry')).to.equal(null);
        root.querySelector<HTMLElement>('summary')!.click();
        await waitUntil(() => Boolean(root.querySelector('[role=alert]')));
        expect(root.querySelector('.entry')).to.equal(null);
    });
});
