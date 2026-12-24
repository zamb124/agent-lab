/**
 * Противоречие памяти агента — карточка в AI suggestions.
 *
 * Глазами обычного пользователя: когда агент в своей памяти наталкивается
 * на противоречие (новое наблюдение спорит со старым убеждением), платформа
 * не перезаписывает молча — в разделе AI suggestions появляется понятная
 * карточка «Memory contradiction»: что случилось, какое наблюдение новое,
 * какое было прежним. Наблюдения — живые ссылки в граф NetWorkle: клик
 * открывает саму сущность. Человек сам решает — принять или отклонить.
 */

import { expectRecordNavigation } from './record-navigation.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import {
    suggestsListOp,
    suggestResolveOp,
    suggestDismissOp,
} from '../../../../apps/networkle/ui/events/resources/suggests.resource.js';
import { entitiesResource } from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/suggests-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-suggests-memory-contradiction.png';
const realRequest = platformWs.request;

function seedNetworkle() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, networkle: networkleEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

const resolvePayloads: Array<Record<string, unknown>> = [];
const dismissPayloads: Array<Record<string, unknown>> = [];
// Честная эмуляция сервера: разобранные suggest меняют статус и больше
// не возвращаются в выдаче pending — как настоящий леджер очереди
const actedSuggestIds = new Set<string>();
const listPayloads: Array<Record<string, unknown>> = [];

const CONTRADICTION_SUGGEST: Record<string, unknown> = {
    suggest_id: 'sg-contra-1',
    suggest_type: 'memory_contradiction',
    status: 'pending',
    target_entity_ids: ['obs-new-1', 'obs-old-1'],
    payload: {
        superseding_observation_id: 'obs-new-1',
        superseded_observation_id: 'obs-old-1',
    },
    namespace: 'agent-brain',
    created_at: '2026-01-01T10:00:00Z',
};

const suggestsFixture: Array<Record<string, unknown>> = [];

describe('networkle suggests memory contradiction card', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/suggests/list_requested') {
                listPayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                const status = String((opts.payload as { status?: string } | undefined)?.status ?? '');
                const items = suggestsFixture
                    .filter((s) => {
                        const sid = String((s as { suggest_id?: string }).suggest_id ?? '');
                        // разобранная карточка живёт в леджере под новым статусом;
                        // из pending она исчезает фильтром ниже, как на сервере
                        if (actedSuggestIds.has(sid) && String((s as { status?: string }).status ?? '') === 'pending') {
                            return false;
                        }
                        return true;
                    })
                    .filter((s) => status.length === 0 || String((s as { status?: string }).status ?? '') === status)
                    .map((s) => ({ ...s }));
                return Promise.resolve({
                    items,
                    total: items.length,
                    limit: 100,
                    offset: 0,
                });
            }
            if (opts.type === 'networkle/entities/item_requested') {
                const id = (opts.payload as { entity_id?: string }).entity_id ?? '';
                const names: Record<string, string> = {
                    'obs-new-1': 'Quarterly target moved to 420 units',
                    'obs-old-1': 'Quarterly target was 380 units',
                    'note-meeting-1': 'Met Ivan Petrov: quarterly target pressure is growing',
                    'person-ivan': 'Ivan Petrov',
                    'person-ivan-dup': 'Ivan Petrov (from sales call)',
                };
                return Promise.resolve({
                    entity_id: id,
                    name: names[id] ?? id,
                    entity_type: 'observation',
                    namespace: 'agent-brain',
                });
            }
            if (opts.type === 'networkle/entities/list_requested') {
                return Promise.resolve({
                    items: [
                        { entity_id: 'obs-new-1', name: 'Quarterly target moved to 420 units', entity_type: 'observation' },
                        { entity_id: 'obs-old-1', name: 'Quarterly target was 380 units', entity_type: 'observation' },
                    ],
                    total: 2,
                    limit: 100,
                    offset: 0,
                });
            }
            if (opts.type === 'networkle/suggests/resolve_requested') {
                const payload = (opts.payload ?? {}) as Record<string, unknown>;
                resolvePayloads.push(payload);
                const sid = String(payload.suggest_id ?? '');
                actedSuggestIds.add(sid);
                return Promise.resolve({ suggest_id: sid, status: 'resolved' });
            }
            if (opts.type === 'networkle/suggests/dismiss_requested') {
                const payload = (opts.payload ?? {}) as Record<string, unknown>;
                dismissPayloads.push(payload);
                const sid = String(payload.suggest_id ?? '');
                actedSuggestIds.add(sid);
                // леджер очереди: карточка не испаряется — меняет статус,
                // журнал Hidden покажет её человеку
                const row = suggestsFixture.find((s) => String((s as { suggest_id?: string }).suggest_id ?? '') === sid);
                if (row !== undefined) (row as { status?: string }).status = 'dismissed';
                return Promise.resolve({ suggest_id: sid, status: 'dismissed' });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        resolvePayloads.length = 0;
        dismissPayloads.length = 0;
        actedSuggestIds.clear();
        listPayloads.length = 0;
        suggestsFixture.length = 0;
        suggestsFixture.push({ ...CONTRADICTION_SUGGEST });
        bootstrapTestBus({
            factories: [suggestsListOp, suggestResolveOp, suggestDismissOp, entitiesResource],
        });
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('карточка противоречия показывает тип и оба наблюдения человеческими именами', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        await waitUntil(() => {
            seedNetworkle();
            const page = document.querySelector('networkle-suggests-page');
            const text = page instanceof HTMLElement ? page.shadowRoot?.textContent ?? '' : '';
            return text.includes('Memory contradiction');
        }, 'contradiction card rendered', { timeout: 6000 });

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');
        const text = page.shadowRoot.textContent ?? '';

        // Человек видит тип карточки и оба наблюдения человеческими именами, не id
        expect(text).to.include('Memory contradiction');
        expect(text).to.include('Quarterly target moved to 420 units');
        expect(text).to.include('Quarterly target was 380 units');
        // Действие на карточке говорит смысл: разбор противоречия — «Mark as reviewed»,
        // а не бессмысленное здесь «Apply» (ничего не применяется — регрессионный замок)
        expect(text).to.include('Mark as reviewed');

        // Иконка типа карточки реально загрузила SVG (а не пустую плашку из-за 404 ассета)
        await waitUntil(() => {
            const iconEl = page.shadowRoot?.querySelector('.suggest-icon platform-icon');
            return Boolean(iconEl instanceof HTMLElement && iconEl.shadowRoot?.querySelector('svg'));
        }, 'suggest card icon svg loaded', { timeout: 4000 });

        const box = page.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(60);
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 900),
            height: Math.min(box.height, 700),
        });
        void stage;
    });
    it('пользователь разрешает противоречие памяти через HITL — resolve уходит штатной командой', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Карточка противоречия отрендерилась с кнопкой разрешения
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('.action-btn.resolve') instanceof HTMLButtonElement;
        }, 'resolve button rendered', { timeout: 6000 });

        // Пользователь нажимает разрешить — память сама нашла конфликт, человек решил
        const resolveButton = page.shadowRoot!.querySelector('.action-btn.resolve');
        if (!(resolveButton instanceof HTMLButtonElement)) throw new Error('resolve button required');
        resolveButton.click();

        // HITL-подтверждение — platform-confirm-modal монтируется прямо в document.body
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal instanceof HTMLElement && modal.shadowRoot !== null;
        }, 'confirm dialog appeared', { timeout: 6000 });
        seedNetworkle();

        // Кадр HITL-момента полным viewport: модаль центрирована в окне,
        // а не в границах страницы — узкий бокс обрезал бы диалог подтверждения
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-contradiction-resolve.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 800,
        });

        // Пользователь подтверждает — кнопка confirm в shadow модали (не btn-secondary)
        const confirmModal = document.querySelector('platform-confirm-modal');
        if (!(confirmModal instanceof HTMLElement) || !confirmModal.shadowRoot) {
            throw new Error('confirm modal required');
        }
        const footerButtons = [...confirmModal.shadowRoot.querySelectorAll('button.btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
        const confirmButton = footerButtons.find((b) => !b.classList.contains('btn-secondary'));
        if (!(confirmButton instanceof HTMLButtonElement)) throw new Error('confirm button required');
        // Кнопка подтверждения согласована с смыслом действия — пользователь понимает,
        // что произойдёт: противоречие будет отмечено разобранным, граф не изменится
        expect((confirmButton.textContent ?? '').trim()).to.equal('Mark as reviewed');
        confirmButton.click();

        // Уходит ОБЫЧНАЯ команда разрешения suggest — никакого memory-only контура
        await waitUntil(() => resolvePayloads.length > 0, 'resolve command emitted', { timeout: 6000 });
        const payload = resolvePayloads[0];
        if (payload === undefined) throw new Error('resolve payload required');
        expect(payload.suggest_id).to.equal('sg-contra-1');
        expect(payload.namespace).to.equal('agent-brain');

        // Диалог реально закрывается для пользователя. platform-confirm-modal —
        // синглтон по дизайну платформы: он НЕ удаляется из document.body, а
        // переходит в open=false — ждём именно пользовательское состояние
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal === null || (modal instanceof HTMLElement && !(modal as { open?: boolean }).open);
        }, 'confirm modal closed', { timeout: 6000 });
    });

    it('пользователь отклоняет противоречие — dismiss уходит штатной командой без подтверждения', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Пользователь изучил пару наблюдений и решил: это не противоречие, скрыть карточку
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('.action-btn.dismiss') instanceof HTMLButtonElement;
        }, 'dismiss button rendered', { timeout: 6000 });
        const dismissButton = page.shadowRoot!.querySelector('.action-btn.dismiss');
        if (!(dismissButton instanceof HTMLButtonElement)) throw new Error('dismiss button required');
        dismissButton.click();

        // Уходит ОБЫЧНАЯ команда отклонения suggest — единый механизм для всех пространств
        await waitUntil(() => dismissPayloads.length > 0, 'dismiss command emitted', { timeout: 6000 });
        const payload = dismissPayloads[0];
        if (payload === undefined) throw new Error('dismiss payload required');
        expect(payload.suggest_id).to.equal('sg-contra-1');
        expect(payload.namespace).to.equal('agent-brain');

        // Dismiss не требует диалога подтверждения — обратимое действие, карточка в фильтре Hidden.
        // Синглтон модали живёт в DOM всегда — проверяем, что он не открыт
        const modalAfter = document.querySelector('platform-confirm-modal');
        const modalOpen = modalAfter instanceof HTMLElement ? Boolean((modalAfter as { open?: boolean }).open) : false;
        expect(modalOpen).to.equal(false);
    });

    it('карточка неприменённого AI-черновика — материал памяти ждёт разбора человеком', async function () {
        this.timeout(15_000);
        // Перестраиваем очередь: в ней черновик анализа заметки о встрече — память,
        // которую AI извлёк из слов, но человек ещё не подтвердил применение
        suggestsFixture.length = 0;
        suggestsFixture.push({
            suggest_id: 'sg-draft-1',
            suggest_type: 'missed_entity',
            status: 'pending',
            target_entity_ids: ['note-meeting-1'],
            payload: { note_id: 'note-meeting-1', draft_version: 2 },
            namespace: 'agent-brain',
            created_at: '2026-01-01T10:00:00Z',
        });

        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Человек видит: это черновик анализа, из какой заметки он родился — словами, не id
        await waitUntil(() => {
            seedNetworkle();
            const deepText = (root: ParentNode): string => {
                let t = root.textContent ?? '';
                for (const el of root.querySelectorAll('*')) {
                    if (el instanceof HTMLElement && el.shadowRoot) t += ' ' + deepText(el.shadowRoot);
                }
                return t;
            };
            return deepText(page.shadowRoot!).includes('Met Ivan Petrov');
        }, 'missed entity card rendered', { timeout: 6000 });

        const deepText = (root: ParentNode): string => {
            let t = root.textContent ?? '';
            for (const el of root.querySelectorAll('*')) {
                if (el instanceof HTMLElement && el.shadowRoot) t += ' ' + deepText(el.shadowRoot);
            }
            return t;
        };
        const text = deepText(page.shadowRoot);
        expect(text).to.include('Met Ivan Petrov');
        // Действие для черновика — именно Apply: здесь оно осмысленно, в отличие
        // от противоречия — per-type словарь действий согласован со смыслом
        expect(text).to.include('Apply');
        expect(text).to.not.include('Mark as reviewed');

        const box = page.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(60);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-missed-entity.png',
            x: 0,
            y: 0,
            width: 1100,
            height: 700,
        });
    });

    it('карточка дубля — гигиена памяти: агент запомнил клиента дважды, человек видит оба человеческими именами', async function () {
        this.timeout(15_000);
        // Память разрослась и в ней два Ивана Петрова: один родился из заметки
        // о встрече, второй — из звонка продаж. Платформа нашла дубль сама.
        suggestsFixture.length = 0;
        suggestsFixture.push({
            suggest_id: 'sg-dup-1',
            suggest_type: 'duplicate',
            status: 'pending',
            target_entity_ids: ['person-ivan', 'person-ivan-dup'],
            payload: { survivor_entity_id: 'person-ivan', source_entity_id: 'person-ivan-dup' },
            namespace: 'agent-brain',
            created_at: '2026-01-01T10:00:00Z',
        });

        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        await waitUntil(() => {
            seedNetworkle();
            const deepText = (root: ParentNode): string => {
                let t = root.textContent ?? '';
                for (const el of root.querySelectorAll('*')) {
                    if (el instanceof HTMLElement && el.shadowRoot) t += ' ' + deepText(el.shadowRoot);
                }
                return t;
            };
            return deepText(page.shadowRoot!).includes('Ivan Petrov (from sales call)');
        }, 'duplicate card rendered', { timeout: 6000 });

        const deepText = (root: ParentNode): string => {
            let t = root.textContent ?? '';
            for (const el of root.querySelectorAll('*')) {
                if (el instanceof HTMLElement && el.shadowRoot) t += ' ' + deepText(el.shadowRoot);
            }
            return t;
        };
        const text = deepText(page.shadowRoot);
        // Оба дубля человеческими именами — человек понимает, что с чем сольётся
        expect(text).to.include('Ivan Petrov');
        expect(text).to.include('Ivan Petrov (from sales call)');
        // Действие для дубля — «Merge entities»: слияние, не применение и не разбор
        expect(text).to.include('Merge entities');
        expect(text).to.not.include('Mark as reviewed');

        const box = page.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(60);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-duplicate.png',
            x: 0,
            y: 0,
            width: 1100,
            height: 700,
        });
    });

    it('пользователь сливает дубли памяти — merge уходит штатной командой после danger-подтверждения', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: агент запомнил Ивана Петрова дважды —
        // из заметки о встрече и из звонка продаж. Платформа сама нашла дубль
        // и предлагает слияние. Человек нажимает «Merge entities», читает
        // понятное предупреждение простыми словами — кто останется, кто будет
        // удалён — и подтверждает. Память снова хранит одного Ивана.
        suggestsFixture.length = 0;
        suggestsFixture.push({
            suggest_id: 'sg-dup-1',
            suggest_type: 'duplicate',
            status: 'pending',
            target_entity_ids: ['person-ivan', 'person-ivan-dup'],
            payload: { survivor_entity_id: 'person-ivan', source_entity_id: 'person-ivan-dup' },
            namespace: 'agent-brain',
            created_at: '2026-01-01T10:00:00Z',
        });

        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Кнопка слияния отрендерилась
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('.action-btn.resolve') instanceof HTMLButtonElement;
        }, 'merge button rendered', { timeout: 6000 });

        // Пользователь нажимает слить — действие подписано человеческим смыслом
        const mergeButton = page.shadowRoot!.querySelector('.action-btn.resolve');
        if (!(mergeButton instanceof HTMLButtonElement)) throw new Error('merge button required');
        expect((mergeButton.textContent ?? '').trim()).to.equal('Merge entities');
        mergeButton.click();

        // HITL-подтверждение слияния — модаль в document.body, вариант danger:
        // слияние необратимо удаляет источник, человек обязан это понять до клика
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal instanceof HTMLElement && modal.shadowRoot !== null;
        }, 'merge confirm dialog appeared', { timeout: 6000 });
        seedNetworkle();
        // fade-in анимация модали: кадр только после её завершения,
        // иначе диалог полупрозрачный и карточка просвечивает сквозь него
        await new Promise((resolve) => setTimeout(resolve, 400));

        // Кадр HITL-момента слияния полным viewport
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-duplicate-merge.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 800,
        });

        const confirmModal = document.querySelector('platform-confirm-modal');
        if (!(confirmModal instanceof HTMLElement) || !confirmModal.shadowRoot) {
            throw new Error('confirm modal required');
        }
        // Диалог объясняет последствия словами не технику: источник удалится,
        // связи и поля переедут в оставшуюся сущность
        const dialogText = confirmModal.shadowRoot.textContent ?? '';
        expect(dialogText).to.include('Merge entities?');
        expect(dialogText).to.include('will be deleted');

        // Пользователь подтверждает слияние
        const footerButtons = [...confirmModal.shadowRoot.querySelectorAll('button.btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
        const confirmButton = footerButtons.find((b) => !b.classList.contains('btn-secondary'));
        if (!(confirmButton instanceof HTMLButtonElement)) throw new Error('confirm button required');
        expect((confirmButton.textContent ?? '').trim()).to.equal('Merge entities');
        confirmButton.click();

        // Уходит ОБЫЧНАЯ команда разрешения suggest — дедупликация памяти это
        // тот же механизм графа, что дедупликация клиентов продаж
        await waitUntil(() => resolvePayloads.length > 0, 'merge command emitted', { timeout: 6000 });
        const payload = resolvePayloads[0];
        if (payload === undefined) throw new Error('merge payload required');
        expect(payload.suggest_id).to.equal('sg-dup-1');
        expect(payload.namespace).to.equal('agent-brain');

        // Диалог реально закрывается — синглтон платформы, ждём open=false
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal === null || (modal instanceof HTMLElement && !(modal as { open?: boolean }).open);
        }, 'merge confirm modal closed', { timeout: 6000 });

        // fade-out модали: open=false приходит в начало анимации закрытия,
        // кадр очереди только после её завершения — иначе диалог ещё виден
        await new Promise((resolve) => setTimeout(resolve, 450));

        // Обратная связь действия: очередь перечитывается с сервера и карточка
        // дубля ИСЧЕЗАЕТ из Pending — человек видит, что его решение сработало,
        // а не гадает по неизменному списку. Пустая очередь говорит человеческим
        // языком: «No pending suggestions» — разбор завершён
        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('No pending suggestions');
        }, 'queue emptied after merge', { timeout: 6000 });
        expect(page.shadowRoot!.textContent ?? '').to.not.include('Ivan Petrov (from sales call)');

        // Кадр очереди после разбора — пустое состояние вместо разобранной карточки
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-after-merge.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 800,
        });
    });

    it('пользователь разрешает противоречие — карточка уходит из очереди, человек видит что решение сработало', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: нажал «Apply newer observation»,
        // подтвердил — и карточка противоречия исчезает из списка ожидающих.
        // Неизменный список после действия заставлял бы сомневаться: сработало
        // ли? Очередь обязана честно показать, что работа сделана.
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Пользователь разрешает противоречие как в основном тесте
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('.action-btn.resolve') instanceof HTMLButtonElement;
        }, 'resolve button rendered', { timeout: 6000 });
        const resolveButton = page.shadowRoot!.querySelector('.action-btn.resolve');
        if (!(resolveButton instanceof HTMLButtonElement)) throw new Error('resolve button required');
        resolveButton.click();

        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal instanceof HTMLElement && modal.shadowRoot !== null;
        }, 'resolve confirm dialog appeared', { timeout: 6000 });
        seedNetworkle();
        await new Promise((resolve) => setTimeout(resolve, 400));
        const confirmModal = document.querySelector('platform-confirm-modal');
        if (!(confirmModal instanceof HTMLElement) || !confirmModal.shadowRoot) {
            throw new Error('confirm modal required');
        }
        const footerButtons = [...confirmModal.shadowRoot.querySelectorAll('button.btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
        const confirmButton = footerButtons.find((b) => !b.classList.contains('btn-secondary'));
        if (!(confirmButton instanceof HTMLButtonElement)) throw new Error('confirm button required');
        confirmButton.click();

        await waitUntil(() => resolvePayloads.length > 0, 'resolve command emitted', { timeout: 6000 });

        // Ждём реального закрытия диалога и конца его fade-out — кадр очереди
        // должен быть чистым, без полупрозрачной модали поверх
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal === null || (modal instanceof HTMLElement && !(modal as { open?: boolean }).open);
        }, 'resolve confirm modal closed', { timeout: 6000 });
        await new Promise((resolve) => setTimeout(resolve, 450));

        // Карточка уходит — очередь пуста человеческими словами
        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('No pending suggestions');
        }, 'queue emptied after resolve', { timeout: 6000 });
        expect(page.shadowRoot!.textContent ?? '').to.not.include('Quarterly target moved to 420 units');

        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-after-resolve.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 800,
        });
    });

    it('вкладка Applied — аудит-след памяти: человек проверяет, какие решения уже применены', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: память разбирается не втайне от человека.
        // Вкладка Applied — это журнал: какие слияния и решения уже применены.
        // Доверие к системе держится на возможности в любой момент вернуться
        // и увидеть, что именно произошло с воспоминаниями. Ни одна memory-система
        // не должна быть чёрным ящиком.
        suggestsFixture.length = 0;
        suggestsFixture.push(
            {
                suggest_id: 'sg-dup-done',
                suggest_type: 'duplicate',
                status: 'resolved',
                target_entity_ids: ['person-ivan', 'person-ivan-dup'],
                payload: { survivor_entity_id: 'person-ivan', source_entity_id: 'person-ivan-dup' },
                namespace: 'agent-brain',
                created_at: '2026-01-01T09:00:00Z',
            },
            {
                suggest_id: 'sg-contra-open',
                suggest_type: 'memory_contradiction',
                status: 'pending',
                target_entity_ids: ['obs-new-1', 'obs-old-1'],
                payload: {
                    superseding_observation_id: 'obs-new-1',
                    superseded_observation_id: 'obs-old-1',
                },
                namespace: 'agent-brain',
                created_at: '2026-01-01T10:00:00Z',
            },
        );

        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Pending по умолчанию: видна только неразобранная карточка противоречия,
        // применённое слияние здесь правильно отсутствует
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('.action-btn.resolve') instanceof HTMLButtonElement;
        }, 'pending card rendered', { timeout: 6000 });

        // Пользователь открывает журнал применённых решений — вкладка Applied
        const chips = [...page.shadowRoot!.querySelectorAll('.filter-chip')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
        const appliedChip = chips.find((b) => (b.textContent ?? '').trim() === 'Applied');
        if (!(appliedChip instanceof HTMLButtonElement)) throw new Error('Applied tab required');
        appliedChip.click();

        // Запрос уходит с фильтром статуса resolved — обычный параметр очереди
        await waitUntil(() => listPayloads.some((p) => p.status === 'resolved'),
            'applied audit query emitted', { timeout: 6000 });

        // Журнал показывает применённое слияние двух Иванов человеческими именами —
        // и НЕ показывает неразобранное противоречие: фильтр честный
        await waitUntil(() => {
            seedNetworkle();
            const text = page.shadowRoot!.textContent ?? '';
            return text.includes('Ivan Petrov');
        }, 'applied merge visible in audit', { timeout: 6000 });
        const auditText = page.shadowRoot!.textContent ?? '';
        expect(auditText).to.not.include('Quarterly target moved to 420 units');

        // Вкладка подсвечена активной — человек понимает, где находится
        expect(appliedChip.classList.contains('active')).to.equal(true);

        // Кадр аудит-следа памяти
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-applied-audit.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 800,
        });
    });

    it('dismiss — полный цикл: карточка уходит из Pending и честно лежит во вкладке Hidden', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: отклонил неверную подсказку — она
        // исчезает из работы, но не испаряется бесследно. Во вкладке Hidden
        // человек всегда может проверить, что именно он скрыл. Память не
        // прячет свои правки от человека даже когда он сам их отклонил.
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Пользователь отклоняет противоречие — без подтверждения, одним кликом
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('.action-btn.dismiss') instanceof HTMLButtonElement;
        }, 'dismiss button rendered', { timeout: 6000 });
        const dismissButton = page.shadowRoot!.querySelector('.action-btn.dismiss');
        if (!(dismissButton instanceof HTMLButtonElement)) throw new Error('dismiss button required');
        dismissButton.click();

        await waitUntil(() => dismissPayloads.length > 0, 'dismiss command emitted', { timeout: 6000 });

        // Карточка уходит из Pending — очередь пустеет человеческими словами
        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('No pending suggestions');
        }, 'queue emptied after dismiss', { timeout: 6000 });

        // Пользователь открывает Hidden — скрытое лежит в журнале честно
        const chips = [...page.shadowRoot!.querySelectorAll('.filter-chip')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
        const hiddenChip = chips.find((b) => (b.textContent ?? '').trim() === 'Hidden');
        if (!(hiddenChip instanceof HTMLButtonElement)) throw new Error('Hidden tab required');
        hiddenChip.click();

        await waitUntil(() => listPayloads.some((p) => p.status === 'dismissed'),
            'hidden audit query emitted', { timeout: 6000 });
        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('Quarterly target moved to 420 units');
        }, 'dismissed card visible in Hidden', { timeout: 6000 });

        // Кадр журнала скрытых — аудит-след работает в обе стороны
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-hidden-audit.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 800,
        });
    });

    it('пользователь принимает AI-черновик — сырой материал заметки становится памятью штатной командой', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: агент прочитал заметку о встрече и
        // разложил её в факты — но память пополнится только когда человек
        // скажет «верно». Apply — это момент рождения воспоминаний: человек
        // одним решением превращает черновик в сущности графа. Механизм тот
        // же штатный resolve очереди — никакого memory-only пути.
        suggestsFixture.length = 0;
        suggestsFixture.push({
            suggest_id: 'sg-draft-1',
            suggest_type: 'missed_entity',
            status: 'pending',
            target_entity_ids: ['note-meeting-1'],
            payload: { note_id: 'note-meeting-1', draft_version: 2 },
            namespace: 'agent-brain',
            created_at: '2026-01-01T10:00:00Z',
        });

        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);max-width:900px;">
                <networkle-suggests-page style="display:block;height:100%;"></networkle-suggests-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-suggests-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('suggests page required');

        // Кнопка принятия черновика отрендерилась
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('.action-btn.resolve') instanceof HTMLButtonElement;
        }, 'apply draft button rendered', { timeout: 6000 });
        const source = page.shadowRoot.querySelector('.target-chip');
        if (!(source instanceof HTMLButtonElement)) throw new Error('source note required');
        expectRecordNavigation(() => source.click(), 'note', 'note-meeting-1');
        const applyButton = page.shadowRoot!.querySelector('.action-btn.resolve');
        if (!(applyButton instanceof HTMLButtonElement)) throw new Error('apply draft button required');
        applyButton.click();

        // Не-деструктивное действие: подтверждение спокойное, без красной кнопки
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal instanceof HTMLElement && modal.shadowRoot !== null;
        }, 'apply confirm dialog appeared', { timeout: 6000 });
        seedNetworkle();
        await new Promise((resolve) => setTimeout(resolve, 400));
        const confirmModal = document.querySelector('platform-confirm-modal');
        if (!(confirmModal instanceof HTMLElement) || !confirmModal.shadowRoot) {
            throw new Error('confirm modal required');
        }
        const footerButtons = [...confirmModal.shadowRoot.querySelectorAll('button.btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
        const confirmButton = footerButtons.find((b) => !b.classList.contains('btn-secondary'));
        if (!(confirmButton instanceof HTMLButtonElement)) throw new Error('confirm button required');
        // принятие черновика не удаляет ничего — кнопка НЕ опасная
        expect(confirmButton.classList.contains('btn-danger')).to.equal(false);
        confirmButton.click();

        // Уходит обычная команда resolve с id черновика — механизм единой очереди
        await waitUntil(() => resolvePayloads.length > 0, 'apply command emitted', { timeout: 6000 });
        const payload = resolvePayloads[0];
        if (payload === undefined) throw new Error('apply payload required');
        expect(payload.suggest_id).to.equal('sg-draft-1');

        // Обратная связь: карточка уходит, очередь пуста — память пополнена
        await waitUntil(() => {
            const modal = document.querySelector('platform-confirm-modal');
            return modal === null || (modal instanceof HTMLElement && !(modal as { open?: boolean }).open);
        }, 'apply confirm modal closed', { timeout: 6000 });
        await new Promise((resolve) => setTimeout(resolve, 450));
        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('No pending suggestions');
        }, 'queue emptied after apply', { timeout: 6000 });

        // Кадр пульта после принятия — черновик стал памятью, работа завершена
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-suggests-after-apply.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 800,
        });
    });

});
