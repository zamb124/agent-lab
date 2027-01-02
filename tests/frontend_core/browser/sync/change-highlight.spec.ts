import { LitElement, render } from 'lit';
import { ChangedEntries, changeHighlight } from '@platform/lib/platform-element/change-highlight.js';
import { expect, fixture, fixtureCleanup, html, nextFrame } from '../helpers/render.js';

describe('Inline restore of a visible field', () => {
    afterEach(fixtureCleanup);

    it('reveals only the latest arrival once it exists, and forgets detached lists', async () => {
        class ArrivalList extends LitElement {
            readonly changes = new ChangedEntries(this);
        }
        customElements.define('test-arrival-list', ArrivalList);
        const host = await fixture<ArrivalList>(html`<test-arrival-list></test-arrival-list>`);
        const list = host.changes;
        const row = document.createElement('div');
        const revealed: string[] = [];
        let scrolls = 0;
        row.scrollIntoView = () => { scrolls++; };
        list.mark('first');
        list.mark('second');
        list.revealOnce(key => {
            revealed.push(key);
            return null;
        });
        expect(list.has('first')).to.equal(true);
        expect(list.has('unrelated')).to.equal(false);
        for (let i = 0; i < 2; i++) {
            list.revealOnce(key => {
                revealed.push(key);
                return row;
            });
        }
        expect(revealed).to.deep.equal(['second', 'second']);
        expect(scrolls).to.equal(1);
        list.mark('first');
        host.remove();
        list.revealOnce(() => row);
        expect(scrolls).to.equal(1);
        expect(list.has('first')).to.equal(false);
        expect(list.has('second')).to.equal(false);
    });

    it('compares committed rows by identity across writers, refreshes and workspace changes', async () => {
        class SnapshotList extends LitElement {
            readonly changes = new ChangedEntries(this);
        }
        customElements.define('test-snapshot-list', SnapshotList);
        const host = await fixture<SnapshotList>(html`<test-snapshot-list></test-snapshot-list>`);
        const changes = host.changes;
        const observe = (scope: string, ...rows: string[]) =>
            changes.observe(scope, rows, row => row.charAt(0), row => row.slice(1));
        const el = document.createElement('div');
        const revealed: string[] = [];
        const reveal = () => changes.revealOnce(id => { revealed.push(id); return el; });
        observe('one', 'a1', 'b2');
        observe('one', 'b2', 'a1');
        reveal();
        expect(revealed).to.deep.equal([]);
        observe('one', 'a2', 'b2');
        reveal();
        observe('one', 'a2', 'b2');
        reveal();
        expect(revealed).to.deep.equal(['a']);
        expect(changes.has('b')).to.equal(false);
        observe('one', 'b2', 'c1');
        expect(changes.has('a')).to.equal(false);
        expect(changes.has('c')).to.equal(true);
        expect(changes.removedCount).to.equal(1);
        observe('one', 'c1', 'b2');
        expect(changes.removedCount).to.equal(1);
        observe('two', 'c3');
        expect(changes.removedCount).to.equal(0);
        reveal();
        expect(changes.has('c')).to.equal(false);
        expect(revealed).to.deep.equal(['a']);
        observe('two');
        expect(changes.removedCount).to.equal(1);
        observe('two', 'c3');
        expect(changes.removedCount).to.equal(0);
        expect(changes.has('c')).to.equal(true);
        host.remove();
        observe('two', 'c4');
        expect(changes.has('c')).to.equal(false);
    });

    it('reveals one rendered change per batch without opening unrelated branches', () => {
        const list = new ChangedEntries({ addController() {}, removeController() {}, requestUpdate() {},
            updateComplete: Promise.resolve(true) });
        const observe = (...values: string[]) =>
            list.observe('team', values, value => value.charAt(0), value => value.slice(1));
        const row = document.createElement('div');
        const actions: string[] = [];
        row.scrollIntoView = () => { actions.push('scroll'); };
        const reveal = () => list.revealOnce(id => id === 'b' ? row : null, id => actions.push('expand ' + id));
        try {
            observe('a0', 'b0', 'c0');
            observe('a1', 'b1', 'c1');
            reveal();
            observe('a1', 'b1', 'c1');
            reveal();
            expect(actions).to.deep.equal(['scroll']);
            expect(['a', 'b', 'c'].every(key => list.has(key))).to.equal(true);
            observe('a2', 'b1', 'c2');
            reveal();
            observe('b1', 'c2');
            list.revealOnce(id => id === 'c' ? row : null);
            reveal();
            expect(actions).to.deep.equal(['scroll', 'expand a', 'scroll']);
        } finally {
            list.clear();
        }
    });

    it('shares one deadline across fields and lists and counts only visible time', async () => {
        const container = await fixture<HTMLElement>(html`<section></section>`);
        const list = new ChangedEntries({ addController() {}, removeController() {}, requestUpdate() {},
            updateComplete: Promise.resolve(true) });
        const browser: Window = window;
        const set = browser.setTimeout;
        const clear = browser.clearTimeout;
        const timers = new Map<number, () => void>();
        let now = 0;
        let hidden = false;
        const show = (value: string) => render(html`<span ?data-remote-change=${changeHighlight('row', value)}></span>`, container);
        try {
            Object.defineProperty(performance, 'now', {configurable: true, value: () => now});
            Object.defineProperty(document, 'hidden', {configurable: true, get: () => hidden});
            browser.setTimeout = (handler, ms, ...args) => {
                const id = set(handler, ms, ...args);
                if (typeof handler === 'function' && ms && ms > 1000) timers.set(id, () => { clear(id); timers.delete(id); handler(); });
                return id;
            };
            browser.clearTimeout = id => { if (id !== undefined) timers.delete(id); clear(id); };
            show('a');
            show('b');
            list.mark('a');
            expect(timers.size).to.equal(1);
            now = 5000;
            hidden = true;
            document.dispatchEvent(new Event('visibilitychange'));
            list.mark('b');
            expect(timers.size).to.equal(0);
            now += 90_000;
            hidden = false;
            document.dispatchEvent(new Event('visibilitychange'));
            expect(timers.size).to.equal(1);
            now += 15_000;
            timers.values().next().value?.();
            expect(list.has('a')).to.equal(false);
            expect(list.has('b')).to.equal(true);
            expect(container.querySelector('[data-remote-change]')).to.equal(null);
            list.clear();
            expect(timers.size).to.equal(0);
        } finally {
            list.clear();
            render(null, container);
            browser.setTimeout = set;
            browser.clearTimeout = clear;
            Reflect.deleteProperty(performance, 'now');
            Reflect.deleteProperty(document, 'hidden');
        }
    });

    it('never restores a recycled row or a superseded value, even if a save finishes late', async () => {
        const host = await fixture<HTMLElement>(html`<section></section>`);
        const requests: string[] = [];
        let finish!: (ok: boolean) => void;
        const pending = new Promise<boolean>(resolve => { finish = resolve; });
        const show = (id: string, value: string, version: string, writable = true) => {
            render(html`${changeHighlight(id, value,
                (changed, button) => html`<span ?data-remote-change=${changed}>${value}</span>${button}`,
                writable ? {
                    label: 'Restore', version,
                    restore: async current => {
                        requests.push([id, value, current].join('/'));
                        return pending;
                    },
                } : undefined,
            )}`, host);
        };
        const undo = () => host.querySelector<HTMLButtonElement>('.restore-change');
        show('a', 'one', 'v1');
        expect(undo()).to.equal(null);
        show('a', 'two', 'v2');
        expect(undo()?.title).to.include('one');
        show('a', 'three', 'v3');
        expect(undo()?.title).to.include('two');
        undo()?.click();
        undo()?.click();
        expect(requests).to.deep.equal(['a/two/v3']);
        expect(undo()?.disabled).to.equal(true);
        show('b', 'new', 'v4');
        expect(undo()).to.equal(null);
        expect(host.querySelector('[data-remote-change]')).to.equal(null);
        show('b', 'edit', 'v5');
        finish(true);
        await nextFrame();
        expect(undo()?.title).to.include('new');
        show('b', 'view only', 'v6', false);
        expect(undo()).to.equal(null);
        expect(host.querySelector('[data-remote-change]')?.textContent).to.equal('view only');
        show('b', 'back', 'v7');
        expect(undo()).to.equal(null);
    });

    it('keeps the previous value on failure and consumes it on successful retry', async () => {
        const host = await fixture<HTMLElement>(html`<section></section>`);
        let attempts = 0;
        const show = (value: string) => render(html`${changeHighlight('row', value,
            (changed, button) => html`<span ?data-remote-change=${changed}>${value}</span>${button}`,
            {label: 'Restore', version: value, restore: () => Promise.resolve(++attempts === 2)},
        )}`, host);
        show('old');
        show('new');
        const undo = () => host.querySelector<HTMLButtonElement>('.restore-change');
        undo()?.click();
        await nextFrame();
        expect(undo()?.disabled).to.equal(false);
        undo()?.click();
        await nextFrame();
        expect(undo()).to.equal(null);
        show('old');
        expect(undo()).to.equal(null);
        expect(attempts).to.equal(2);
    });
});
