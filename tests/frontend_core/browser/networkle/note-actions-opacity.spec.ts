/**
 * Заметка: отмена, сохранение и обновление резюме на общей непрозрачности.
 * Пустая новая заметка остаётся формой и объясняет, чего не хватает.
 */

import { contrast } from '../helpers/contrast.js';
import { mockApiFetch } from '../helpers/fake-fetch.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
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

const READY_SHOT = '/tmp/note-actions-ready.png';
const SAVING_SHOT = '/tmp/note-actions-saving.png';
const UPLOADING_SHOT = '/tmp/note-actions-uploading.png';
const SUMMARY_SHOT = '/tmp/note-summary-refresh.png';
const realRequest = platformWs.request;

const NOTE = {
    entity_id: 'note-1',
    name: 'Встреча с верфью',
    description: 'Обсудили сроки поставки корпуса и цену металла.',
    note_date: '2026-11-28T10:00:00.000Z',
    attributes: {
        ai_summary: 'Договорились о корпусе и цене металла.',
    },
};

type NoteCard = HTMLElement & {
    note: Record<string, unknown> | null;
    mode: string;
    aiAnalyzing: boolean;
    aiStartError: string;
    aiStatusText: string;
    aiTask: Record<string, unknown>;
    updateComplete: Promise<boolean>;
};

function isNoteCard(el: Element): el is NoteCard {
    return el instanceof HTMLElement
        && 'note' in el
        && 'mode' in el
        && 'aiAnalyzing' in el
        && typeof el.aiAnalyzing === 'boolean'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function noteCard(): NoteCard {
    const el = document.querySelector('networkle-note-card-view');
    if (el === null || !isNoteCard(el)) throw new Error('note card required');
    return el;
}

function byTitle(root: NoteCard, title: string): HTMLButtonElement {
    const found = [...shadow(root).querySelectorAll('button')].find(
        (node) => node instanceof HTMLButtonElement && node.getAttribute('title') === title,
    );
    if (!(found instanceof HTMLButtonElement)) throw new Error(`button ${title} required`);
    return found;
}

function saveButton(root: NoteCard): HTMLButtonElement {
    const button = shadow(root).querySelector('button.pill-btn');
    if (!(button instanceof HTMLButtonElement)) throw new Error('save button required');
    return button;
}

async function shoot(el: Element, path: string): Promise<void> {
    if (!(el instanceof HTMLElement)) throw new Error(`shot target ${path} required`);
    const box = el.getBoundingClientRect();
    if (box.width < 160 || box.height < 36 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`note clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('note action opacity', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};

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
        await ensureTokensLoaded();
        platformWs.request = () => new Promise(() => {});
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

    it('keeps the note title and actions visible beside the service sidebar', async () => {
        const card = await fixture<NoteCard>(html`
            <networkle-note-card-view style="width:560px;height:440px" .mode=${'view'} .note=${NOTE}></networkle-note-card-view>
        `);
        const root = shadow(card);
        const header = qs(root, '.header');
        const title = qs(root, '.title');
        expect(title.clientWidth).to.be.greaterThan(200);
        expect(header.scrollWidth).to.equal(header.clientWidth);
        expect(qs(root, '.sidebar').getBoundingClientRect().top)
            .to.be.at.least(qs(root, '.main').getBoundingClientRect().bottom);
    });

    it('показывает актуальную ошибку и позволяет убрать недоступную ссылку без удаления файла', async () => {
        let changes = 0;
        const previous = platformWs.request;
        let unlink: unknown;
        platformWs.request = opts => {
            if (opts.type !== 'networkle/attachments/remove_requested') return previous(opts);
            unlink = opts.payload;
            return Promise.resolve(null);
        };
        const note = { ...NOTE, attributes: { ...NOTE.attributes, ai_analysis_last_error: 'Старая ошибка воркера' } };
        const data = { attachments: [{ document_id: 'file-lost', status: 'missing' }] };
        const card = await fixture<NoteCard>(html`
            <networkle-note-card-view style="width:1180px;height:780px"
                .mode=${'view'} .note=${note} .card=${data}
                @attachments-changed=${() => { changes++; }}></networkle-note-card-view>
        `);
        const root = shadow(card);
        const files = qs(root, '.networkle-files');
        const remove = qs(files, 'platform-button');
        expect(qs<HTMLButtonElement>(files, '.field-pill-file-ref-open').disabled).to.equal(true);
        expect(remove.textContent?.trim()).to.equal('Убрать ссылку');
        expect(files.textContent).not.to.contain('file-lost');
        expect(qs(root, '.summary-attachment-notice[role="status"]').textContent).to.contain('будут пропущены');
        await shoot(files, '/tmp/networkle-unlink.png');
        card.aiStartError = 'Добавьте текст заметки';
        await elementUpdated(card);
        const alert = qs(root, '.summary-analysis-error[role="alert"]');
        expect(alert.textContent).to.contain(card.aiStartError);
        expect(alert.textContent).not.to.contain('Старая ошибка воркера');
        expect(qs(root, '.summary-text').textContent).to.contain(NOTE.attributes.ai_summary);
        card.aiStartError = '';
        card.note = { ...NOTE, attributes: { ...NOTE.attributes, ai_analysis_skipped_attachments: 1 } };
        await elementUpdated(card);
        expect(root.querySelector('.summary-analysis-error')).to.equal(null);
        expect(qs(root, '.summary-attachment-notice').textContent).to.contain('1');
        await shoot(qs(root, '.summary-card'), '/tmp/networkle-partial.png');
        card.style.width = '360px';
        await elementUpdated(card);
        expect(files.scrollWidth).to.equal(files.clientWidth);
        await shoot(files, '/tmp/networkle-unlink-mobile.png');
        qs<HTMLButtonElement>(shadow(remove), 'button').click();
        await waitUntil(() => changes === 1, 'обновление карточки после отвязки', { timeout: 2000 });
        expect(unlink).to.deep.equal({ entity_id: NOTE.entity_id, attachment_id: 'file-lost' });
    });

    it('в свойствах снимает только выбранную ссылку при сохранении и оставляет атрибуты анализа серверу', async () => {
        const previous = platformWs.request;
        const writes: unknown[] = [];
        platformWs.request = opts => {
            if (opts.type !== 'networkle/entities/update_requested') return previous(opts);
            writes.push(opts.payload);
            return Promise.resolve(NOTE);
        };
        const attachments = [
            { document_id: 'lost', status: 'missing' },
            { document_id: 'live', status: 'ready', filename: 'План.txt' },
        ];
        const card = await fixture<NoteCard>(html`
            <networkle-note-card-view style="width:960px;height:640px"
                .mode=${'edit'} .note=${NOTE} .card=${{ attachments }}></networkle-note-card-view>
        `);
        const root = shadow(card);
        const remove = qs(root, '.networkle-files platform-button');
        expect(remove.textContent?.trim()).to.equal('Убрать ссылку');
        qs<HTMLButtonElement>(shadow(remove), 'button').click();
        await elementUpdated(card);
        expect(writes).to.have.length(0);
        expect(qs(root, '.networkle-files').textContent).to.contain('План.txt');
        saveButton(card).click();
        await waitUntil(() => writes.length === 1);
        expect(writes[0]).to.have.deep.property('attachment_ids', ['live']);
        expect(writes[0]).not.to.have.property('attributes');
        expect(writes[0]).to.have.property('description', NOTE.description);
    });

    it('сохранение и резюме гасят кнопки общей непрозрачностью', async () => {
        let cancels = 0;
        let saved = 0;
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island data-shot="note" style="display:block;width:960px;">
                    <networkle-note-card-view
                        style="display:block;width:100%;height:440px;"
                        .mode=${'edit'}
                        .note=${NOTE}
                        @cancel=${() => { cancels += 1; }}
                        @saved=${() => { saved += 1; }}
                    ></networkle-note-card-view>
                </platform-island>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('action opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const card = noteCard();
        await elementUpdated(card);
        await waitUntil(() => saveButton(card).textContent?.includes('Сохранить') === true, 'save label', { timeout: 3000 });

        const island = document.querySelector('platform-island[data-shot="note"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('note island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');

        const title = shadow(card).querySelector('textarea.title-input');
        if (!(title instanceof HTMLTextAreaElement)) throw new Error('note title required');
        expect(title.value).to.equal('Встреча с верфью');
        const cancel = byTitle(card, 'Отмена');
        const save = saveButton(card);
        const picker = shadow(card).querySelector('platform-button[aria-label="Добавить файл"]');
        const attach = picker?.shadowRoot?.querySelector('button');
        if (!(attach instanceof HTMLButtonElement)) throw new Error('file picker required');
        expect(cancel.disabled).to.equal(false);
        expect(save.disabled).to.equal(false);
        expect(attach.disabled).to.equal(false);
        expect(getComputedStyle(cancel).opacity).to.equal('1');
        const saveStyle = getComputedStyle(save);
        expect(saveStyle.opacity).to.equal('1');
        expect(contrast(saveStyle.color, saveStyle.backgroundColor)).to.be.at.least(4.5);
        expect(getComputedStyle(cancel).width).to.equal('48px');
        expect(getComputedStyle(save).height).to.equal('48px');
        const header = shadow(card).querySelector('header.header');
        if (!(header instanceof HTMLElement)) throw new Error('note header required');
        await shoot(header, READY_SHOT);

        let finishUpdate = () => {};
        const response = new Promise<typeof NOTE>(resolve => { finishUpdate = () => resolve(NOTE); });
        const previous = platformWs.request;
        let patch: unknown;
        platformWs.request = opts => {
            if (opts.type !== 'networkle/entities/update_requested') return previous(opts);
            patch = opts.payload;
            return response;
        };
        save.click();
        await waitUntil(() => saveButton(card).disabled === true, 'saving', { timeout: 3000 });
        expect(patch).not.to.have.property('attachment_ids');
        expect(patch).not.to.have.property('attributes');
        expect(saveButton(card).textContent?.includes('Сохранение...')).to.equal(true);
        expect(byTitle(card, 'Отмена').disabled).to.equal(true);
        expect(attach.disabled).to.equal(true);
        expect(getComputedStyle(byTitle(card, 'Отмена')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(saveButton(card)).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(byTitle(card, 'Отмена')).cursor).to.equal('not-allowed');
        expect(getComputedStyle(attach).opacity).to.equal(mutedOpacity);
        byTitle(card, 'Отмена').click();
        expect(cancels).to.equal(0);
        await shoot(header, SAVING_SHOT);

        finishUpdate();
        await waitUntil(() => saved === 1 && !saveButton(card).disabled, 'saved', { timeout: 3000 });
        expect(saved).to.equal(1);
        expect(getComputedStyle(saveButton(card)).opacity).to.equal('1');
        expect(saveButton(card).textContent?.includes('Сохранить')).to.equal(true);

        restoreFetch();
        restoreFetch = mockApiFetch(() => new Promise(() => {}));
        const avatarFile = new File([new Uint8Array([137, 80, 78, 71])], 'drawing.png', { type: 'image/png' });
        const input = qs<HTMLInputElement>(shadow(card), 'input[type=file]');
        const files = new DataTransfer();
        files.items.add(avatarFile);
        input.files = files.files;
        let uploadId = '';
        const unsubscribe = getPlatformBus().subscribeAny(event => {
            if (event.type === platformFileCreateOp.events.REQUESTED) uploadId = event.id;
        });
        input.dispatchEvent(new Event('change'));
        unsubscribe();
        expect(uploadId).not.to.equal('');
        await waitUntil(() => saveButton(card).disabled === true, 'uploading', { timeout: 3000 });
        expect(byTitle(card, 'Отмена').disabled).to.equal(false);
        expect(getComputedStyle(byTitle(card, 'Отмена')).opacity).to.equal('1');
        expect(getComputedStyle(saveButton(card)).opacity).to.equal(mutedOpacity);
        expect(saveButton(card).textContent?.includes('Сохранить')).to.equal(true);
        saveButton(card).click();
        expect(byTitle(card, 'Отмена').disabled).to.equal(false);
        await shoot(header, UPLOADING_SHOT);
        restoreFetch();

        getPlatformBus().dispatch('platform/file_create/succeeded', {
            result: { file_id: 'file-1', original_name: 'drawing.png', file_size: 4 },
        }, { source: 'local', causation_id: uploadId });
        await waitUntil(() => saveButton(card).disabled === false, 'uploaded', { timeout: 3000 });
        byTitle(card, 'Отмена').click();
        expect(cancels).to.equal(1);

        card.mode = 'view';
        card.aiAnalyzing = true;
        card.aiStatusText = 'Читаем заметку';
        card.aiTask = { stage: 'preparing', progress_pct: 40 };
        await elementUpdated(card);
        const refresh = byTitle(card, 'Обновить резюме');
        await waitUntil(() => refresh.disabled === true, 'summary busy', { timeout: 3000 });
        expect(getComputedStyle(refresh).opacity).to.equal(mutedOpacity);
        refresh.click();
        const summary = shadow(card).querySelector('section.summary-card');
        if (!(summary instanceof HTMLElement)) throw new Error('summary card required');
        card.note = { ...NOTE, attributes: { ...NOTE.attributes, ai_analysis_processing: { reason: 'input', parts: 4 } } };
        card.aiTask = { stage: 'document_parts', progress_pct: 60, payload: { completed_parts: 3 } };
        await elementUpdated(card);
        expect(summary.textContent).to.contain('Анализируем по частям · Готово частей 3');
        expect(summary.querySelector('[aria-valuenow]')).to.equal(null);
        expect(summary.querySelector('.analysis-notice')).to.equal(null);
        card.aiAnalyzing = false;
        await elementUpdated(card);
        expect(summary.querySelector('.analysis-notice .analysis-settings')?.getAttribute('href'))
            .to.equal('/ai-router/providers?capability=llm_chat');
        card.aiAnalyzing = true;
        card.aiTask = { stage: 'summarizing', progress_pct: 40 };
        await elementUpdated(card);
        const status = shadow(card).querySelector('.context-progress [role="status"]');
        expect(status?.textContent?.trim()).to.equal('Составляем сводку по вложениям');
        expect(shadow(card).querySelector('.context-progress [role="progressbar"]')?.getAttribute('aria-valuenow')).to.equal('40');
        expect(shadow(card).querySelectorAll('.context-progress .context-mark').length).to.equal(1);
        await shoot(summary, SUMMARY_SHOT);

        card.note = null;
        card.mode = 'edit';
        await elementUpdated(card);
        await waitUntil(() => saveButton(card).textContent?.includes('Создать заметку') === true, 'create label', { timeout: 3000 });
        const draftTitle = shadow(card).querySelector('textarea.title-input');
        if (!(draftTitle instanceof HTMLTextAreaElement)) throw new Error('draft title required');
        expect(draftTitle.value).to.equal('');
        expect(draftTitle.placeholder).to.equal('Название заметки');
        saveButton(card).click();
        await elementUpdated(card);
        const error = shadow(card).querySelector('.form-error');
        if (!(error instanceof HTMLElement) || error.textContent === null) throw new Error('create error required');
        expect(error.textContent.trim()).to.equal('Заполните заголовок или текст заметки');
        expect(saveButton(card).disabled).to.equal(false);
        expect(card.mode).to.equal('edit');
    });
});
