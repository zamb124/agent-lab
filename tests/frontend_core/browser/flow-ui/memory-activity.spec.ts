/**
 * Активность памяти в ленте разговора: артефакты ``memory:recall:*``/``memory:retain:*``
 * из A2A-стрима становятся чипами «Вспомнил N из памяти»/«Запомнил новое» — в любом
 * варианте чата, который потребляет каноничный taskActivity. Имена записей и каналы
 * поиска видны пользователю в detail, honor «show_activity: false» скрывает всё.
 */

import { expect } from '../helpers/render.js';
import { taskActivity } from '@platform/lib/flow-ui/runtime/conversation.js';
import { renderActivityChips } from '../helpers/activity-chips-render.js';

function recallArtifact(suffix: string, payload: Record<string, unknown>) {
    return { artifactId: `memory:recall:${suffix}`, name: `memory:recall:${suffix}`, parts: [{ data: payload }] };
}

function retainArtifact(suffix: string, payload: Record<string, unknown>) {
    return { artifactId: `memory:retain:${suffix}`, name: `memory:retain:${suffix}`, parts: [{ data: payload }] };
}

function taskWith(artifacts: unknown[]) {
    return { id: 'task-1', artifacts, status: { state: 'completed' } };
}

describe('flow-ui memory activity', () => {
    it('recall artifact становится чипом «Вспомнил N из памяти» с именами и каналами', () => {
        const task = taskWith([recallArtifact('a1', {
            kind: 'recall',
            namespace: 'agent-memory',
            hit_count: 3,
            channels: { text: 2, semantic: 1 },
            top: [
                { name: 'Решение по закупке', entity_type: 'fact', score: 0.9 },
                { name: 'Поставщик Луч', entity_type: 'company', score: 0.7 },
            ],
            duration_ms: 42,
        })]);
        const items = taskActivity(task as never, {} as never, 'ru');
        expect(items).to.have.length(1);
        const item = items[0]!;
        expect(item.kind).to.equal('memory');
        expect(item.status).to.equal('done');
        expect(item.label).to.contain('3');
        expect(item.label).to.contain('памяти');
        expect(item.detail).to.contain('Решение по закупке');
        expect(item.detail).to.contain('Поставщик Луч');
        expect(item.detail).to.contain('текст');
        expect(item.detail).to.contain('смысл');
    });

    it('recall без попаданий — честный чип «не нашёл»', () => {
        const task = taskWith([recallArtifact('a2', {
            kind: 'recall', namespace: 'agent-memory', hit_count: 0, channels: {}, top: [], duration_ms: 5,
        })]);
        const items = taskActivity(task as never, {} as never, 'ru');
        expect(items).to.have.length(1);
        expect(items[0]!.label).to.contain('не нашёл');
    });

    it('retain artifact становится чипом «Запомнил новое»', () => {
        const task = taskWith([retainArtifact('b1', {
            kind: 'retain', namespace: 'agent-memory', written_count: 2, types: { note: 1, fact: 1 },
        })]);
        const items = taskActivity(task as never, {} as never, 'ru');
        expect(items).to.have.length(1);
        expect(items[0]!.kind).to.equal('memory_retain');
        expect(items[0]!.label).to.contain('Запомнил');
    });

    it('en-локаль рендерит человеческие подписи', () => {
        const task = taskWith([recallArtifact('a3', {
            kind: 'recall', namespace: 'agent-memory', hit_count: 2, channels: { graph: 1 }, top: [], duration_ms: 5,
        })]);
        const items = taskActivity(task as never, {} as never, 'en');
        expect(items[0]!.label).to.contain('Recalled 2');
        expect(items[0]!.detail).to.contain('graph');
    });

    it('show_activity=false скрывает memory-чипы', () => {
        const task = taskWith([recallArtifact('a4', {
            kind: 'recall', namespace: 'agent-memory', hit_count: 1, channels: {}, top: [], duration_ms: 5,
        })]);
        const items = taskActivity(task as never, { show_activity: false } as never, 'ru');
        expect(items).to.have.length(0);
    });

    it('чип памяти рендерится с brain-иконкой и фиолетовым data-kind', async () => {
        const html = await renderActivityChips([{
            id: 'x', kind: 'memory', status: 'done', label: 'Вспомнил 2 из памяти', detail: 'Факт А',
        }], 'ru');
        expect(html).to.contain('data-kind="memory"');
        expect(html).to.contain('brain-icon');
        expect(html).to.contain('Вспомнил 2 из памяти');
    });
it('recall чип несёт структурную деталь для раскрывающейся карточки', () => {
        const task = taskWith([recallArtifact('d1', {
            kind: 'recall',
            namespace: 'agent-memory',
            hit_count: 2,
            channels: { text: 1, graph: 1 },
            top: [
                { name: 'Решение по закупке', entity_type: 'fact', score: 0.9 },
                { name: 'Поставщик Луч', entity_type: 'company', score: 0.6 },
            ],
            duration_ms: 42,
        })]);
        const items = taskActivity(task as never, {} as never, 'ru');
        const memory = items[0]!.memory!;
        expect(memory.kind).to.equal('recall');
        expect(memory.namespace).to.equal('agent-memory');
        expect(memory.hitCount).to.equal(2);
        expect(memory.durationMs).to.equal(42);
        expect(memory.channels).to.deep.equal(['text', 'graph']);
        expect(memory.entities).to.have.length(2);
        expect(memory.entities[0]!.name).to.equal('Решение по закупке');
        expect(memory.entities[0]!.entityType).to.equal('fact');
    });

    it('ссылки из опубликованной памяти видны в обоих языках чата', async () => {
        const task = taskWith([recallArtifact('source', {
            kind: 'recall', namespace: 'publication:example', hit_count: 1,
            channels: { graph: 1 },
            top: [{ name: 'Статья 614', entity_type: 'reference', score: 1, source_url: 'https://example.org/doc#p690' }],
        })]);
        for (const locale of ['ru', 'en'] as const) {
            const items = taskActivity(task as never, {} as never, locale);
            const markup = await renderActivityChips(items.map(item => ({ ...item })), locale);
            expect(markup).to.contain('Статья 614');
            expect(markup).to.contain('href="https://example.org/doc#p690"');
            expect(markup).to.contain(locale === 'ru' ? 'источник' : 'source');
        }
    });

    it('memory-бадж раскрывается карточкой с сущностями, скорами и метаданными', async () => {
        const html = await renderActivityChips([{
            id: 'x', kind: 'memory', status: 'done', label: 'Вспомнил 5 из памяти', detail: '',
            memory: {
                kind: 'recall', namespace: 'agent-memory', hitCount: 5, writtenCount: 0,
                durationMs: 42, channels: ['text', 'semantic'],
                entities: [
                    { name: 'Решение по закупке', entityType: 'fact', score: 0.9 },
                    { name: 'Поставщик Луч', entityType: 'company', score: 0.6 },
                ],
            },
        }], 'ru');
        expect(html).to.contain('fu-memory-chip');
        expect(html).to.contain('<details');
        expect(html).to.contain('memory-detail');
        expect(html).to.contain('Показано 2 из 5');
        expect(html).to.contain('Решение по закупке');
        expect(html).to.contain('Поставщик Луч');
        expect(html).to.contain('data-type="fact"');
        expect(html).to.contain('data-type="company"');
        expect(html).to.contain('score-bar');
        expect(html).to.contain('42');
        expect(html).to.contain('agent-memory');
    });
});
