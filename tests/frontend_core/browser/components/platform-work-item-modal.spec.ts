import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import { fixture, html, expect, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, settleAnimations } from '../helpers/dom.js';
import { workItem } from '../../helpers/work-item.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { renderWorkItemLink } from '@platform/lib/components/platform-work-item-badge.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-work-item-modal.js';

describe('Linked task in a host workspace', function () {
    this.timeout(25000);
    const original = platformWs.request;
    afterEach(() => {
        platformWs.request = original;
        document.documentElement.removeAttribute('data-theme');
    });

    for (const [source, width, theme] of [['flows', 1280, 'light'], ['wiki', 390, 'dark']] as const) {
        it(`opens from ${source} without selecting the parent or losing keyboard focus`, async () => {
            const id = 'review-27';
            const task = { ...workItem(id, 'Согласовать договор поставки'), state: 'in_progress',
                priority: 'normal', kind: 'generic', description: 'Проверить даты отгрузки и ответить партнёру.' };
            const bus = await bootstrapLocalizedTestBus(source, { factories: [...worktrackerWorkItemFactories] });
            bus.dispatch('team/members/loaded', { items: [{ user_id: 'u-1', name: 'Alex' }] });
            let reads = 0;
            platformWs.request = opts => {
                if (opts.type !== 'worktracker/work_items/item_requested') return original(opts);
                reads++;
                return Promise.resolve(task);
            };
            await ensureTokensLoaded();
            await setViewport({ width, height: 844 });
            document.documentElement.dataset.theme = theme;
            const url = location.href;
            let selected = false;
            const host = await fixture<HTMLElement>(html`<section style="background:var(--island-bg);position:fixed;inset:0;padding:var(--space-6)">
                <div @click=${() => { selected = true; }}>${renderWorkItemLink(source, id)}</div>
                <platform-modal-stack></platform-modal-stack>
            </section>`);
            const badge = qs(host, 'platform-work-item-badge');
            const trigger = qs(shadow(badge), 'button');
            await waitUntil(() => !trigger.hasAttribute('disabled'), 'loaded link');
            trigger.focus();
            await sendKeys({ press: 'Enter' });
            const modal = () => document.querySelector<HTMLElement>('platform-work-item-modal');
            await waitUntil(() => modal()?.shadowRoot?.querySelector('platform-work-item-detail')
                ?.shadowRoot?.querySelector('.title-block platform-field'), 'loaded detail');
            const dialog = qs(document.body, 'platform-work-item-modal');
            const detail = shadow(qs(shadow(dialog), 'platform-work-item-detail'));
            const editor = qs(detail, 'platform-markdown-editor');
            await waitUntil(() => shadow(editor).querySelector('.cm-content')?.textContent?.includes('отгрузки'),
                'linked description rendered', { timeout: 5000 });
            await document.fonts.ready;
            await settleAnimations(dialog);
            expect(reads).to.equal(2);
            expect(selected).to.equal(false);
            expect(qs(shadow(dialog), 'a.header-btn').getAttribute('href')).to.equal(`/worktracker/tasks/${id}?from=${source}`);
            expect(shadow(editor).querySelector('.cm-lineNumbers')).to.equal(null);
            const panel = qs(shadow(dialog), '.modal');
            expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
            expect(qs(detail, '.inspector').getBoundingClientRect().bottom).to.be.at.most(editor.getBoundingClientRect().top);
            await executeServerCommand('review-screenshot', { path: `/tmp/linked-task-${source}.png` });
            await sendKeys({ press: 'Escape' });
            await waitUntil(() => !modal() && shadow(badge).activeElement === trigger);
            expect(location.href).to.equal(url);
        });
    }
});
