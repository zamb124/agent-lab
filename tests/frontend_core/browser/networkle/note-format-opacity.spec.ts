/** Оформление заметки, стоимость и прогресс в одной строке. */
import { mockApiFetch } from '../helpers/fake-fetch.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { prices, signIn } from '../helpers/company-prices.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import {
    entitiesResource,
    entityUpdateOp,
    entitySearchOp,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { attachmentUploadOp, attachmentDeleteOp } from '../../../../apps/networkle/ui/events/resources/attachments.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import { graphViewSlice } from '../../../../apps/networkle/ui/events/resources/graph-view.resource.js';
import { relationshipsResource } from '../../../../apps/networkle/ui/events/resources/relationships.resource.js';
import { noteComposeSlice } from '../../../../apps/networkle/ui/events/resources/note-compose.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/networkle/ui/components/note-card-view.js';

const READY_SHOT = '/tmp/note-format-ready.png';
const BUSY_SHOT = '/tmp/note-format-busy.png';

const NOTE = {
    entity_id: 'note-1',
    name: 'Встреча с верфью',
    description: 'Обсудили сроки поставки корпуса и цену металла.',
    note_date: '2026-11-28T10:00:00.000Z',
    attributes: {},
};

type NoteCard = HTMLElement & {
    note: Record<string, unknown> | null;
    mode: string;
    markdownFormatting: boolean;
    markdownFormatProgress: { done: number; total: number } | null;
    updateComplete: Promise<boolean>;
};

const realRequest = platformWs.request;

function isNoteCard(el: Element): el is NoteCard {
    return el instanceof HTMLElement
        && 'markdownFormatting' in el
        && typeof el.markdownFormatting === 'boolean'
        && 'note' in el
        && 'mode' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function noteCard(): NoteCard {
    const el = document.querySelector('networkle-note-card-view');
    if (el === null || !isNoteCard(el)) throw new Error('note card required');
    return el;
}

function formatButton(root: NoteCard): HTMLButtonElement {
    const button = shadow(root).querySelector('button.note-markdown-format-btn');
    if (!(button instanceof HTMLButtonElement)) throw new Error('format button required');
    return button;
}

async function shoot(root: NoteCard, path: string): Promise<void> {
    const textBox = qs(shadow(root), 'article.markdown').getBoundingClientRect();
    const tools = qs(shadow(root), '.format-tools').getBoundingClientRect();
    const top = Math.min(textBox.top, tools.top);
    const bottom = Math.max(textBox.bottom, tools.bottom);
    const left = Math.min(textBox.left, tools.left);
    const right = Math.max(textBox.right, tools.right);
    const pad = 16;
    const box = {
        x: left - pad,
        y: top - pad,
        width: right - left + pad * 2,
        height: bottom - top + pad * 2,
    };
    if (box.width < 200 || box.height < 48 || box.y < 0 || box.y + box.height > window.innerHeight) {
        throw new Error(`note clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', { path, ...box });
}

describe('note markdown formatting', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};
    let result: ReturnType<typeof prices>;

    beforeEach(async () => {
        await bootstrapLocalizedTestBus('networkle', {
            factories: [
                entitiesResource,
                entityUpdateOp,
                entitySearchOp,
                entityTypesResource,
                attachmentUploadOp,
                attachmentDeleteOp,
                platformFileCreateOp,
                namespacesResource,
                graphViewSlice,
                noteComposeSlice,
                relationshipsResource,
            ],
        });
        result = prices('Альфа', '0');
        result.model_routes.llm_format_markdown = 'free';
        result.rates.push({key: 'embedding', state: 'paid', amount: '0.003', example_quantity: 1000, example_total: '3'});
        platformWs.request = async request => request.type === 'frontend/billing/quotes_requested' ? result : realRequest.call(platformWs, request);
        signIn('Альфа');
        await ensureTokensLoaded();
        restoreFetch = mockApiFetch(async () => Response.json({ items: [], total: 0 }));
        await setViewport({ width: 1200, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        restoreFetch();
        fixtureCleanup();
    });

    it('открывает цену отдельно и заменяет команду прогрессом без сдвига текста', async () => {
        let formats = 0;
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="note" style="display:block;width:960px;">
                    <networkle-note-card-view
                        style="display:block;width:100%;height:440px;"
                        .note=${NOTE}
                        @format-markdown-request=${() => { formats += 1; }}
                    ></networkle-note-card-view>
                </platform-island>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('format opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const card = noteCard();
        await elementUpdated(card);
        await waitUntil(() => formatButton(card).getAttribute('title') === 'Оформить текст в Markdown', 'format label', { timeout: 3000 });

        const island = document.querySelector('platform-island[data-shot="note"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('note island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');

        const ready = formatButton(card);
        expect(ready.disabled).to.equal(false);
        expect(getComputedStyle(ready).opacity).to.equal('1');
        expect(ready.textContent?.trim()).to.equal('Оформить');
        const root = shadow(card);
        const tools = qs(root, '.format-tools');
        const initial = tools.getBoundingClientRect();
        const text = qs(root, 'article.markdown');
        const origin = text.getBoundingClientRect();
        expect(root.querySelector('.format-status')).to.equal(null);
        const title = shadow(card).querySelector('h1.title');
        if (!(title instanceof HTMLElement) || title.textContent === null) throw new Error('note title required');
        expect(title.textContent.trim()).to.equal('Встреча с верфью');
        expect(shadow(card).querySelector('article.markdown')?.textContent).to.contain('сроки поставки');
        await shoot(card, READY_SHOT);

        const price = shadow(card).querySelector('.format-tools platform-price-chip[action="formatting"]');
        const trigger = price?.shadowRoot?.querySelector('button');
        if (!(trigger instanceof HTMLButtonElement)) throw new Error('format price trigger required');
        expect(ready.contains(trigger)).to.equal(false);
        const outer = getComputedStyle(tools).borderStartStartRadius;
        expect(getComputedStyle(ready).borderStartStartRadius).to.equal(outer);
        expect(getComputedStyle(ready).borderStartEndRadius).to.equal('0px');
        expect(getComputedStyle(trigger).borderStartStartRadius).to.equal('0px');
        expect(getComputedStyle(trigger).borderStartEndRadius).to.equal(outer);
        const priceBox = trigger.getBoundingClientRect();
        const command = ready.getBoundingClientRect();
        expect(priceBox.left).to.be.closeTo(command.right, 1);
        expect(priceBox.top).to.be.closeTo(command.top, 1);
        expect(priceBox.height).to.equal(command.height);
        trigger.click();
        expect(formats).to.equal(0);
        await waitUntil(() => trigger.getAttribute('aria-expanded') === 'true');
        expect(trigger.dataset.mode).to.equal('paid');
        const detail = price?.shadowRoot?.querySelector('article');
        expect(detail?.textContent).to.contain('Оформление заметки').and.contain('Бесплатно').and.contain('0,003').and.not.contain('price.');
        expect(detail?.querySelector('[data-primary="embedding"]')?.textContent).to.contain('Векторизация').and.contain('0,003');
        await executeServerCommand('review-screenshot', {path: '/tmp/note-format-price.png', x: 0, y: 0, width: 1060, height: 640});
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => trigger.getAttribute('aria-expanded') === 'false');
        ready.click();
        expect(formats).to.equal(1);

        card.markdownFormatting = true;
        card.markdownFormatProgress = { done: 1, total: 4 };
        await elementUpdated(card);
        const busy = formatButton(card);
        expect(busy.disabled).to.equal(true);
        expect(getComputedStyle(busy).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(busy).cursor).to.equal('not-allowed');
        expect(getComputedStyle(busy).visibility).to.equal('hidden');
        const status = qs(tools, '.format-status');
        expect(qs(status, '[role=status]').getAttribute('aria-label')).to.contain('Часть 1 из 4');
        expect(status.textContent).to.contain('25%');
        expect(qs(status, '[role=progressbar]').getAttribute('aria-valuenow')).to.equal('25');
        expect(status.getBoundingClientRect().width).to.equal(command.width);
        expect(tools.getBoundingClientRect().width).to.equal(initial.width);
        expect(text.getBoundingClientRect().top).to.equal(origin.top);
        expect(getComputedStyle(text).opacity).to.equal('1');
        busy.click();
        expect(formats).to.equal(1);
        await shoot(card, BUSY_SHOT);

        card.markdownFormatProgress = null;
        await elementUpdated(card);
        expect(status.title).to.equal('Форматирование в Markdown…');
        expect(status.textContent).not.to.contain('%');
        expect(qs(status, '[role=progressbar]').hasAttribute('aria-valuenow')).to.equal(false);
        expect(formatButton(card).disabled).to.equal(true);
        expect(tools.getBoundingClientRect().width).to.equal(initial.width);
        expect(text.getBoundingClientRect().top).to.equal(origin.top);
        expect(trigger.isConnected).to.equal(true);

        card.note = { ...NOTE, description: '' };
        await elementUpdated(card);
        expect(root.querySelector('.format-status [role=progressbar]')).to.exist;
        expect(root.querySelector('button.note-markdown-format-btn, .empty-text')).to.equal(null);
        card.markdownFormatting = false;
        await elementUpdated(card);
        expect(shadow(card).querySelector('button.note-markdown-format-btn')).to.equal(null);
        const empty = shadow(card).querySelector('.empty-text');
        if (!(empty instanceof HTMLElement) || empty.textContent === null) throw new Error('empty note text required');
        expect(empty.textContent.trim()).to.equal('Начните писать…');
        empty.click();
        await waitUntil(
            () => Boolean(shadow(card).querySelector('platform-markdown-editor')?.shadowRoot?.querySelector('.cm-focused')),
            'empty note is ready for typing after one click', { timeout: 5000 },
        );
    });

    it('держит две независимые цели на узкой карточке и не меняет ширину на 100%', async () => {
        result.rates = [{ key: 'embedding', state: 'free', amount: '0', example_quantity: 1000, example_total: '0' }];
        await setViewport({ width: 360, height: 800 });
        await fixture(html`<networkle-note-card-view .note=${NOTE}></networkle-note-card-view>`);
        const card = noteCard();
        const root = shadow(card);
        const tools = qs(root, '.format-tools');
        const price = qs(tools, 'platform-price-chip');
        const trigger = qs(shadow(price), 'button');
        await waitUntil(() => trigger.dataset.mode === 'free');
        expect(qs(trigger, '.price-sign > platform-icon').getAttribute('name')).to.equal('tag');
        expect(qs(trigger, '.price-check platform-icon').getAttribute('name')).to.equal('check');
        const action = formatButton(card);
        expect(action.getAttribute('aria-label')).to.equal('Оформить текст в Markdown');
        expect(getComputedStyle(qs(action, '.format-label')).display).to.equal('none');
        const initial = tools.getBoundingClientRect();
        const tap = matchMedia('(pointer:coarse), (hover:none)').matches ? 48 : 44;
        for (const target of [action, trigger]) {
            const box = target.getBoundingClientRect();
            expect(box.width).to.be.at.least(tap);
            expect(box.height).to.be.at.least(tap);
        }
        expect(trigger.getBoundingClientRect().left).to.be.at.least(action.getBoundingClientRect().right);
        card.markdownFormatting = true;
        card.markdownFormatProgress = { done: 100, total: 100 };
        await elementUpdated(card);
        expect(qs(tools, '.format-status').textContent).to.contain('100%');
        expect(tools.getBoundingClientRect().width).to.equal(initial.width);
        expect(tools.getBoundingClientRect().height).to.equal(initial.height);
        card.markdownFormatting = false;
        await elementUpdated(card);
        expect(formatButton(card).disabled).to.equal(false);
        expect(getComputedStyle(action).visibility).to.equal('visible');
        expect(tools.querySelector('[role=progressbar]')).to.equal(null);
    });

    it('показывает одну метку области видимости и убирает её на обычной заметке', async () => {
        await fixture(html`<networkle-note-card-view .note=${NOTE}></networkle-note-card-view>`);
        const card = noteCard();
        for (const [scope, label] of Object.entries({ agent: 'Общая', user: 'Собеседник', session: 'Сессия' })) {
            card.note = { ...NOTE, attributes: { scope, subject_user_id: 'user-id', session_id: 'session-id' } };
            await card.updateComplete;
            const badges = shadow(card).querySelectorAll('[data-scope-stamp]');
            expect(badges.length).to.equal(1);
            const badge = badges.item(0);
            expect(badge.getAttribute('data-scope-stamp')).to.equal(scope);
            expect(badge.getAttribute('title')).to.equal(scope === 'agent' ? label : scope + '-id');
            expect(getComputedStyle(badge).borderRadius).to.equal('9999px');
            expect(badge.getBoundingClientRect().height).to.equal(20);
            expect(badge.textContent?.trim()).to.equal(label);
            expect(badge.getBoundingClientRect().width).to.be.greaterThan(0);
        }
        card.note = NOTE;
        await card.updateComplete;
        expect(shadow(card).querySelector('[data-scope-stamp]')).to.equal(null);
    });

    it('без заметки открывается форма создания', async () => {
        const card = document.createElement('networkle-note-card-view');
        if (!isNoteCard(card)) throw new Error('note card required');
        card.mode = 'view';
        card.note = null;
        document.body.appendChild(card);
        await card.updateComplete;
        expect(card.mode).to.equal('edit');
        expect(card.shadowRoot?.querySelector('button.note-markdown-format-btn')).to.equal(null);
        const fields = shadow(card).querySelectorAll('.note-fields platform-field');
        expect(Array.from(fields, field => field.getAttribute('type'))).to.deep.equal(['date', 'array']);
        card.remove();
    });
});
