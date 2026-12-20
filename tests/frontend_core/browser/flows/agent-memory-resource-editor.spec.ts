/**
 * Привязка памяти к агенту — это имя пространства NetWorkle, и ничего больше.
 *
 * Глазами обычного пользователя: чтобы агент помнил факты из разговоров,
 * в ресурсе «Agent memory» пишешь имя пространства — того самого банка памяти,
 * который видишь в NetWorkle рядом с клиентами и сделками. Никакой отдельной
 * «подключённой памяти», серверов, ключей или адресов: память агента живёт
 * в обычном графе, поэтому вся настройка — одно человеческое имя пространства.
 * Подсказка поля говорит это прямо: explicit NetWorkle namespace name.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import flowsRu from '../../../../core/i18n/translations/ru/flows.json' with { type: 'json' };
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import '@platform/lib/components/fields/platform-field.js';
import '../../../../apps/flows/ui/components/resources/flows-agent-memory-resource-editor.js';
import { namespaceEnsureOp, namespacesResource } from '../../../../apps/crm/ui/events/resources/namespaces.resource.js';
import '../../../../apps/flows/ui/components/resources/flows-memory-catalog.js';
import { memoryRecallOp, memoryCatalogOp, memoryPolicyOp, memoryReadOp, memoryPublishOp, memoryWithdrawOp } from '../../../../apps/crm/ui/events/resources/memory.resource.js';
import {
    entitiesResource,
    entitySearchOp,
    entityAggregateOp,
    entityUpdateOp,
} from '../../../../apps/crm/ui/events/resources/entities.resource.js';
import { influenceGraphOp } from '../../../../apps/crm/ui/events/resources/graph.resource.js';
import { entityTypesResource } from '../../../../apps/crm/ui/events/resources/entity-types.resource.js';
import { relationshipTypesResource } from '../../../../apps/crm/ui/events/resources/relationship-types.resource.js';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };

const SHOT = '/tmp/flows-agent-memory-resource-editor.png';

function seedCopy(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, flows: flowsEn, platform: platformEn, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function editor(): HTMLElement {
    const el = document.querySelector('flows-agent-memory-resource-editor');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) throw new Error('memory resource editor required');
    return el;
}


// Глубокие обходы shadow-оболочек: лейблы и тексты живут во вложенных platform-field
function deepText(root: ParentNode): string {
    let t = root.textContent ?? '';
    for (const el of root.querySelectorAll('*')) {
        if (el instanceof HTMLElement && el.shadowRoot) t += ' ' + deepText(el.shadowRoot);
    }
    return t;
}
function deepQuery(root: ParentNode, selector: string): HTMLElement | null {
    for (const el of root.querySelectorAll('*')) {
        if (el instanceof HTMLElement) {
            if (el.matches(selector)) return el;
            if (el.shadowRoot) {
                const found = deepQuery(el.shadowRoot, selector);
                if (found !== null) return found;
            }
        }
    }
    return null;
}

const MEMORY_RESOURCE = {
    resource_id: 'res-memory-1',
    resource_type: 'agent_memory',
    name: 'Agent memory',
    description: '',
    tags: [],
    config: { namespace: '' },
};

describe('flows agent-memory resource — привязка памяти именем пространства NetWorkle', () => {
    before(async () => {
        await setViewport({ width: 1360, height: 900 });
    });
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: [namespaceEnsureOp, namespacesResource, memoryCatalogOp, memoryPolicyOp, memoryPublishOp, memoryWithdrawOp, memoryReadOp, memoryRecallOp, entitiesResource, entitySearchOp, entityAggregateOp, entityUpdateOp, influenceGraphOp, entityTypesResource, relationshipTypesResource] });
        seedCopy();
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });
    it('selects a read-only publication without exposing publisher actions to readers', async function () {
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
            locale: 'ru', bundle: { flows: flowsRu },
        }, { source: 'system' });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, {
            locale: 'ru', default_namespace: 'flows',
        }, { source: 'system' });
        const publication = {
            title: 'Трудовое право РФ', description: 'Сверхурочная работа и средний заработок. Ссылки на официальные публикации.',
            publication_id: 'ru-law', revision: 1, publisher_id: 'system',
        };
        bus.subscribeType(memoryCatalogOp.events.REQUESTED, event => {
            queueMicrotask(() => bus.dispatch(memoryCatalogOp.events.SUCCEEDED, { result: {
                publications: [publication], banks: [{ namespace: 'team-handbook', read_only: true }],
                can_publish: false, can_manage: false,
            } }, { causation_id: event.id, source: 'http' }));
        });
        const choices: unknown[] = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:20px;width:355px;">
                <flows-memory-catalog .selected=${['team-handbook']}
                    @bank-select=${(event: CustomEvent) => choices.push(event.detail)}>
                </flows-memory-catalog>
            </div>`);
        const catalog = stage.querySelector('flows-memory-catalog');
        if (!catalog?.shadowRoot) throw new Error('catalog required');
        const root = catalog.shadowRoot;
        await waitUntil(() => root.querySelectorAll('article').length === 2, 'catalog loaded');
        expect(root.querySelectorAll('[data-selected]').length).to.equal(1);
        expect(deepText(root)).not.to.contain('Создать публичный банк');
        expect(deepText(root)).to.contain('Только чтение');
        const add = deepQuery(root, '[data-address="publication:ru-law"] [data-bank-add]');
        if (!add) throw new Error('add button required');
        add.click();
        expect(choices).to.deep.equal([publication]);
        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-memory-public-catalog.png', x: 0, y: 0, width: box.width, height: box.height,
        });
        const search = deepQuery(root, 'input');
        if (!(search instanceof HTMLInputElement)) throw new Error('search input required');
        search.value = 'SySTem  ЗАРАБОТОК право';
        search.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await waitUntil(() => root.querySelectorAll('article').length === 1, 'category filtered');
        expect(root.querySelector('[data-address="publication:ru-law"]')).to.exist;
        search.value = 'нет такого банка';
        search.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await waitUntil(() => root.querySelectorAll('article').length === 0, 'no matches');
        expect(deepText(root)).to.contain('ничего не найдено');
        const reset = deepQuery(root, '[data-reset]');
        if (!reset) throw new Error('reset button required');
        reset.click();
        await waitUntil(() => root.querySelectorAll('article').length === 2, 'all banks restored');
        expect(search.value).to.equal('');
        search.value = 'TEAM handbook';
        search.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await waitUntil(() => root.querySelectorAll('article').length === 1, 'normalized company bank');
        expect(root.querySelector('[data-selected]')).to.exist;
    });

    it('lets the publisher review an edition without publishing on edit', async () => {
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        const publication = {
            title: 'Staff guide', description: 'Guidelines', publication_id: 'staff',
            revision: 2, publisher_id: 'system',
        };
        let published = 0;
        bus.subscribeType(memoryPublishOp.events.REQUESTED, event => {
            published += 1;
            queueMicrotask(() => bus.dispatch(memoryPublishOp.events.FAILED,
                { message: 'Unavailable' }, { causation_id: event.id, source: 'http' }));
        });
        bus.subscribeType(memoryCatalogOp.events.REQUESTED, event => {
            queueMicrotask(() => bus.dispatch(memoryCatalogOp.events.SUCCEEDED, { result: {
                publications: [publication], banks: [], can_publish: true, can_manage: true,
            } }, { causation_id: event.id, source: 'http' }));
        });
        const stage = await fixture<TestEl>(html`<flows-memory-catalog></flows-memory-catalog>`);
        const root = stage.shadowRoot!;
        const button = (label: string) => Array.from(root.querySelectorAll<HTMLElement>('platform-button'))
            .find(element => element.textContent?.trim() === label);
        await waitUntil(() => !!button('New edition'), 'publisher controls');
        button('New edition')!.click();
        await waitUntil(() => root.querySelectorAll('article platform-field').length === 3, 'edition form');
        expect(root.textContent).to.contain('staff · 3');
        const fields = Array.from(root.querySelectorAll('article platform-field'));
        ['Terms', 'First article', 'https://example.org/terms'].forEach((value, index) =>
            fields[index]!.dispatchEvent(new CustomEvent('change', { detail: { value } })));
        await waitUntil(() => !button('Review edition')?.hasAttribute('disabled'), 'review enabled');
        button('Review edition')!.click();
        await waitUntil(() => !!button('Publish for everyone'), 'review before publishing');
        expect(root.textContent).to.contain('First article');
        expect(root.textContent).to.contain('https://example.org/terms');
        expect(published).to.equal(0);
        button('Publish for everyone')?.click();
        await waitUntil(() => !!root.querySelector('[role=alert]'), 'failed publication');
        expect(published).to.equal(1);
        expect(root.textContent).to.contain('First article');
        root.querySelector<HTMLElement>('.actions platform-button')?.click();
        await waitUntil(() => !!button('Review edition'), 'back to the draft');
        expect(root.querySelector('[role=alert]')).to.equal(null);
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('пользователь пишет имя банка памяти — привязка уходит обычным config.namespace без единого memory-only поля', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const changes: Array<Record<string, unknown>> = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:24px;max-width:640px;">
                <flows-agent-memory-resource-editor
                    resourceId="res-memory-1"
                    .resource=${{ ...MEMORY_RESOURCE }}
                    @change=${(e: CustomEvent) => {
                        // change пузырится и от самого поля ({value}), и от редактора ({resourceId, patch}) —
                        // привязка ресурса только в событии с patch
                        const detail = e.detail as Record<string, unknown> | null;
                        if (detail !== null && typeof detail === 'object' && 'patch' in detail) {
                            changes.push(detail);
                        }
                    }}
                ></flows-agent-memory-resource-editor>
            </div>
        `);
        void stage;

        // Поле привязки отрендерилось с человеческой подписью
        await waitUntil(() => {
            const field = editor().shadowRoot!.querySelector('platform-field');
            return field instanceof HTMLElement && field.shadowRoot !== null;
        }, 'namespace field rendered', { timeout: 6000 });

        const field = editor().shadowRoot!.querySelector('platform-field');
        if (!(field instanceof HTMLElement) || !field.shadowRoot) throw new Error('namespace field required');
        // Гонка async bootstrap i18n: пересеиваем до появления человеческих текстов
        await waitUntil(() => {
            seedCopy();
            return deepText(field.shadowRoot!).includes('Memory bank');
        }, 'field label human', { timeout: 6000 });
        expect(deepText(field.shadowRoot!)).to.include('Memory bank');

        // Пользователь пишет имя своего банка памяти — того, что создал в NetWorkle
        // platform-field — диспетчер: input живёт во вложенном виджете, глубокий поиск
        const input = deepQuery(field.shadowRoot!, 'input');
        if (!(input instanceof HTMLInputElement)) throw new Error('namespace input required');
        input.value = 'agent-brain';
        // Только input: виджет сам переводит его в компонентный change с {value}.
        // Синтетический change без detail дошёл бы пузырём до редактора и затёр
        // бы namespace пустым — урок двухуровневой событийной цепи полей
        input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // Привязка уходит патчем обычного конфига ресурса: config.namespace и ничего больше —
        // никаких memory-only серверов, ключей, endpoint'ов или store id
        await waitUntil(() => changes.length > 0, 'binding change emitted', { timeout: 6000 });
        const last = changes[changes.length - 1];
        if (last === undefined) throw new Error('change detail required');
        const patch = last.patch as Record<string, unknown> | undefined;
        if (patch === undefined) throw new Error('change patch required');
        const config = patch.config as Record<string, unknown> | undefined;
        if (config === undefined) throw new Error('config patch required');
        expect(config.namespace).to.equal('agent-brain');
        expect(Object.keys(config)).to.deep.equal(['namespace']);

        // даём float-анимации лейбла завершиться: значение появилось —
        // лейбл улетает наверх с transition, кадр только после settle
        await new Promise((resolve) => setTimeout(resolve, 400));

        // Чистый кадр заполненного редактора — до всяких подсказок
        const box = editor().getBoundingClientRect();
        expect(box.height).to.be.greaterThan(40);
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x - 16),
            y: Math.max(0, box.y - 16),
            width: Math.min(box.width + 32, 900),
            height: Math.min(box.height + 32, 700),
        });

        // Пользователь неуверен, что писать, — кликает «?» и читает объяснение:
        // имя пространства NetWorkle, созданного из шаблона agent memory
        const hintHost = deepQuery(field.shadowRoot!, 'platform-help-hint');
        if (!(hintHost instanceof HTMLElement) || !hintHost.shadowRoot) throw new Error('help hint required');
        const hintTrigger = hintHost.shadowRoot.querySelector('.hint-root');
        if (!(hintTrigger instanceof HTMLElement)) throw new Error('hint trigger required');
        hintTrigger.click();
        await waitUntil(() => {
            seedCopy();
            return deepText(hintHost.shadowRoot!).includes('NetWorkle');
        }, 'hint explains NetWorkle namespace', { timeout: 6000 });
        const hintText = deepText(hintHost.shadowRoot!);
        expect(hintText).to.include('NetWorkle');
        expect(hintText).to.include('bank');

        // Кадр открытой подсказки полным viewport — popover шире редактора
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-agent-memory-resource-hint.png',
            x: 0,
            y: 0,
            width: 1100,
            height: 800,
        });
    });
    it('из редактора памяти есть переход в банк — ссылка «Open memory in NetWorkle» активирует пространство и ведёт в ленту', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        // Пользователь вошёл в компанию — переход обязан активировать пространство именно в ней
        getPlatformBus().dispatch(
            CoreEvents.AUTH_USER_LOADED,
            { user: { user_id: 'u1', name: 'User', company_id: 'company-1' } },
            { source: 'system' },
        );
        localStorage.removeItem('platform:crm:last_namespace_by_company');

        const stage = await fixture<TestEl>(html`
            <div style="padding:24px;max-width:640px;">
                <flows-agent-memory-resource-editor
                    resourceId="res-memory-1"
                    .resource=${{ ...MEMORY_RESOURCE, config: { namespace: 'agent-brain' } }}
                ></flows-agent-memory-resource-editor>
            </div>
        `);
        void stage;

        // Ссылка перехода видна, когда пространство привязано
        await waitUntil(() => {
            seedCopy();
            const link = editor().shadowRoot!.querySelector('a.open-memory');
            return link instanceof HTMLAnchorElement && link.textContent !== null && link.textContent.includes('Open memory');
        }, 'open memory link rendered', { timeout: 6000 });
        const link = editor().shadowRoot!.querySelector('a.open-memory');
        if (!(link instanceof HTMLAnchorElement)) throw new Error('open memory link required');
        expect(link.getAttribute('href')).to.equal('/crm/notes');
        expect(link.textContent ?? '').to.include('NetWorkle');

        // Клик: навигацию гасим (тест не уходит со страницы), запись выбора обязана случиться
        link.addEventListener('click', (event) => event.preventDefault());
        // Подписка на шину: переход обязан не только вести в банк, но и создать его
        // из шаблона agent_memory, если пространства ещё нет — настройка одним кликом
        const ensureCalls: Array<Record<string, unknown>> = [];
        const unsubscribe = getPlatformBus().subscribeType(namespaceEnsureOp.events.REQUESTED, (event) => {
            ensureCalls.push((event.payload ?? {}) as Record<string, unknown>);
        });
        link.click();
        const raw = localStorage.getItem('platform:crm:last_namespace_by_company');
        if (raw === null) throw new Error('namespace selection persisted required');
        const map = JSON.parse(raw) as Record<string, string>;
        expect(map['company-1']).to.equal('agent-brain');

        // Банк создаётся из шаблона при первом переходе — пользователь не заводит пространство руками
        await waitUntil(() => ensureCalls.length > 0, 'ensure namespace requested', { timeout: 6000 });
        unsubscribe();
        const ensurePayload = ensureCalls[0];
        if (ensurePayload === undefined) throw new Error('ensure payload required');
        expect(ensurePayload.name).to.equal('agent-brain');
        expect(ensurePayload.template_id).to.equal('agent_memory');

        // Пересеиваем копию до человеческих текстов (гонка async bootstrap i18n),
        // иначе кадр ловит сырые ключи вместо переводов
        await waitUntil(() => {
            seedCopy();
            const linkText = editor().shadowRoot!.querySelector('a.open-memory')?.textContent ?? '';
            const allText = deepText(editor().shadowRoot!);
            return linkText.includes('Open memory') && !allText.includes('resource_editor.');
        }, 'human copy settled', { timeout: 6000 });

        editor().shadowRoot!.querySelector('a.open-memory')?.scrollIntoView({ block: 'center' });
        const box = editor().getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-agent-memory-open-link.png',
            x: Math.max(0, box.x - 16),
            y: Math.max(0, box.y - 16),
            width: Math.min(box.width + 32, 900),
            height: Math.min(box.height + 32, 700),
        });
    });
    it('поле имени предлагает существующие банки памяти компании — выбор в один клик, без угадывания имён', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const stage = await fixture<TestEl>(html`
            <div style="padding:24px;max-width:640px;">
                <flows-agent-memory-resource-editor
                    resourceId="res-memory-1"
                    .resource=${{ ...MEMORY_RESOURCE }}
                ></flows-agent-memory-resource-editor>
            </div>
        `);
        void stage;

        // Бэкенд отвечает списком пространств компании: два банка памяти и одно
        // обычное рабочее пространство — в подсказки обязаны попасть только банки
        getPlatformBus().dispatch(
            'crm/namespaces/list_loaded',
            {
                items: [
                    { name: 'agent-brain', kind: 'company_workspace', crm_settings: { agent_memory_bank: true } },
                    { name: 'sales-memory', kind: 'company_workspace', crm_settings: { agent_memory_bank: true } },
                    { name: 'clients', kind: 'company_workspace', crm_settings: { agent_memory_bank: false } },
                ],
                total: 3,
                limit: 200,
                offset: 0,
            },
            { source: 'system' },
        );

        // datalist с подсказками появляется внутри виджета поля — глубокий обход shadow
        await waitUntil(() => {
            const field = editor().shadowRoot!.querySelector('platform-field');
            if (!(field instanceof HTMLElement) || field.shadowRoot === null) return false;
            const datalist = deepQuery(field.shadowRoot!, 'datalist');
            return datalist instanceof HTMLDataListElement && datalist.querySelectorAll('option').length === 2;
        }, 'memory bank suggestions rendered', { timeout: 6000 });

        const field = editor().shadowRoot!.querySelector('platform-field');
        if (!(field instanceof HTMLElement) || field.shadowRoot === null) throw new Error('namespace field required');
        const datalist = deepQuery(field.shadowRoot!, 'datalist');
        if (!(datalist instanceof HTMLDataListElement)) throw new Error('suggestions datalist required');
        const values = [...datalist.querySelectorAll('option')].map((option) => option.value);
        expect(values).to.deep.equal(['agent-brain', 'sales-memory']);

        // Кадр поля с готовыми подсказками — пользователь не угадывает имена банков
        const box = editor().getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-agent-memory-bank-picker.png',
            x: Math.max(0, box.x - 16),
            y: Math.max(0, box.y - 16),
            width: Math.min(box.width + 32, 900),
            height: Math.min(box.height + 32, 700),
        });
    });

    it('разработчик агента настраивает память человеческими параметрами — глубина, размер, свежесть, захват', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const changes: Array<Record<string, unknown>> = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:24px;max-width:640px;">
                <flows-agent-memory-resource-editor
                    resourceId="res-memory-1"
                    .resource=${{ ...MEMORY_RESOURCE, config: { namespace: 'agent-brain' } }}
                    @change=${(e: CustomEvent) => {
                        const detail = e.detail as Record<string, unknown> | null;
                        if (detail !== null && typeof detail === 'object' && 'patch' in detail) {
                            changes.push(detail);
                        }
                    }}
                ></flows-agent-memory-resource-editor>
            </div>
        `);
        void stage;

        // Все пять контролов настройки отрендерились: банк + четыре параметра поведения
        await waitUntil(() => {
            seedCopy();
            const fields = editor().shadowRoot!.querySelectorAll('platform-field');
            return fields.length >= 5;
        }, 'memory tuning fields rendered', { timeout: 6000 });
        const fields = [...editor().shadowRoot!.querySelectorAll('platform-field')];
        const types = fields.map((f) => f.getAttribute('type'));
        expect(types).to.include('enum');
        expect(types.filter((t) => t === 'number').length).to.equal(2);
        expect(types.filter((t) => t === 'boolean').length).to.equal(3);

        // Подписи человеческие — разработчик читает смысл, а не ключи конфига
        const allText = deepText(editor().shadowRoot!);
        expect(allText).to.include('Memory depth');
        expect(allText).to.include('Memory size in context');
        expect(allText).to.include('Forget older than');
        expect(allText).to.include('Remember conversations');
        expect(allText).to.include('Show sources');
        // Закон видимости: банк по умолчанию представлен в чате — тумблер человеческий и рядом с остальными
        expect(allText).to.include('Show memory in chat');

        // Разработчик меняет размер памяти в контексте — уходит patch config.max_tokens
        const numberFields = fields.filter((f) => f.getAttribute('type') === 'number');
        const tokensField = numberFields[0];
        if (!(tokensField instanceof HTMLElement) || !tokensField.shadowRoot) throw new Error('tokens field required');
        const numInput = deepQuery(tokensField.shadowRoot!, 'input');
        if (!(numInput instanceof HTMLInputElement)) throw new Error('tokens input required');
        numInput.value = '4096';
        numInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await waitUntil(() => changes.some((c) => {
            const patch = c.patch as Record<string, unknown> | undefined;
            const config = patch?.config as Record<string, unknown> | undefined;
            return config?.max_tokens === 4096;
        }), 'max_tokens patch emitted', { timeout: 6000 });

        // Разработчик выключает автозапоминание — уходит patch config.capture_enabled=false
        const boolFields = fields.filter((f) => f.getAttribute('type') === 'boolean');
        const captureField = boolFields[0];
        if (!(captureField instanceof HTMLElement) || !captureField.shadowRoot) throw new Error('capture field required');
        const toggle = deepQuery(captureField.shadowRoot!, 'button[role="switch"]');
        if (!(toggle instanceof HTMLButtonElement)) throw new Error('capture toggle required');
        toggle.click();
        await waitUntil(() => changes.some((c) => {
            const patch = c.patch as Record<string, unknown> | undefined;
            const config = patch?.config as Record<string, unknown> | undefined;
            return config?.capture_enabled === false;
        }), 'capture_enabled patch emitted', { timeout: 6000 });

        // Патчи несут только обычный config ресурса — никаких memory-only полей вне config
        const lastChange = changes[changes.length - 1];
        if (lastChange === undefined) throw new Error('change detail required');
        const patch = lastChange.patch as Record<string, unknown>;
        expect(Object.keys(patch)).to.deep.equal(['config']);
    });

    it('recall-отладчик: разработчик проверяет, что вспомнит агент, — с каналами находки и честным молчанием', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const stage = await fixture<TestEl>(html`
            <div style="padding:24px;max-width:640px;">
                <flows-agent-memory-resource-editor
                    resourceId="res-memory-1"
                    .resource=${{ ...MEMORY_RESOURCE, config: { namespace: 'agent-brain' } }}
                ></flows-agent-memory-resource-editor>
            </div>
        `);
        void stage;

        // Секция отладчика отрендерилась с человеческим заголовком
        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('Search this bank');
        }, 'probe section rendered', { timeout: 6000 });

        // Разработчик вводит тестовый запрос и запускает проверку
        const probeField = deepQuery(editor().shadowRoot!, '.probe-input');
        if (!(probeField instanceof HTMLElement) || probeField.shadowRoot === null) throw new Error('probe field required');
        const probeInput = deepQuery(probeField.shadowRoot, 'input');
        if (!(probeInput instanceof HTMLInputElement)) throw new Error('probe input required');
        probeInput.value = 'what did Ivan say about deadlines?';
        probeInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        const probeButton = deepQuery(editor().shadowRoot!, '.probe-button');
        if (!(probeButton instanceof HTMLElement)) throw new Error('probe button required');
        // Backend отвечает recall-выдачей с каналами находки — каноничный мок:
        // подписка на REQUESTED, succeeded с causation_id in-flight команды
        let probeAnswer: Record<string, unknown> = {
            namespace: 'agent-brain',
            namespaces: ['agent-brain'],
            recall_mission: 'Return only facts that help answer precisely.',
            items: [
                {
                    entity_id: 'e1',
                    namespace: 'agent-brain',
                    entity_type: 'fact',
                    name: 'Deadline preference',
                    content: 'Ivan wants the report before Friday noon.',
                    score: 0.87,
                    match_types: ['text', 'semantic'],
                    evidence_entity_ids: [],
                    source_note_id: null,
                    source_excerpt: null,
                },
                {
                    entity_id: 'e2',
                    namespace: 'agent-brain',
                    entity_type: 'observation',
                    name: 'Ivan is deadline-driven',
                    content: 'Ivan consistently anchors work to hard deadlines.',
                    score: 0.61,
                    match_types: ['graph'],
                    evidence_entity_ids: ['e1'],
                    source_note_id: null,
                    source_excerpt: null,
                },
            ],
        };
        const bus = getPlatformBus();
        bus.subscribeType(memoryRecallOp.events.REQUESTED, (event) => {
            queueMicrotask(() => {
                bus.dispatch(
                    memoryRecallOp.events.SUCCEEDED,
                    { result: probeAnswer },
                    { causation_id: event.id, source: 'http' },
                );
            });
        });

        // lit re-render после input — микротаска: ждём, пока кнопка разблокируется,
        // иначе клик прилетает в ещё disabled кнопку пустого запроса и браузер глушит его
        await waitUntil(() => {
            const btn = deepQuery(editor().shadowRoot!, '.probe-button') as (HTMLElement & { disabled?: boolean }) | null;
            return btn !== null && btn.disabled === false;
        }, 'probe button enabled', { timeout: 6000 });
        const freshButton = deepQuery(editor().shadowRoot!, '.probe-button');
        if (!(freshButton instanceof HTMLElement)) throw new Error('probe button required');
        freshButton.click();

        // Отладчик показывает находки с человеческими метками каналов — не сырыми ключами
        await waitUntil(() => {
            seedCopy();
            const text = deepText(editor().shadowRoot!);
            return text.includes('Ivan wants the report before Friday noon.');
        }, 'probe result rendered', { timeout: 6000 });
        const resultText = deepText(editor().shadowRoot!);
        expect(resultText).to.include('Deadline preference');
        expect(resultText).to.include('Ivan consistently anchors work to hard deadlines.');
        expect(resultText).to.include('Text');
        expect(resultText).to.include('Semantic');
        expect(resultText).to.include('Graph');
        expect(resultText).to.include('0.87');
        expect(resultText).to.include('Return only facts that help answer precisely.');

        // Честное молчание: пустая выдача — понятное объяснение, а не пустой экран
        const probeButton2 = deepQuery(editor().shadowRoot!, '.probe-button');
        if (!(probeButton2 instanceof HTMLElement)) throw new Error('probe button required');
        probeAnswer = { namespace: 'agent-brain', namespaces: ['agent-brain'], recall_mission: null, items: [] };
        probeButton2.click();
        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('No matches');
        }, 'honest empty probe rendered', { timeout: 6000 });
        expect(deepText(editor().shadowRoot!)).to.include('Try a shorter query');

        editor().shadowRoot!.querySelector('.probe-empty')?.scrollIntoView({ block: 'center' });
        const box = editor().getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/flows-agent-memory-probe.png',
            x: Math.max(0, box.x - 16),
            y: Math.max(0, box.y - 16),
            width: Math.min(box.width + 32, 900),
            height: Math.min(box.height + 32, 900),
        });
    });
    /** Каноничный мок живого банка: aggregate отдаёт счётчики типов, query — ленту сущностей. */
    function mockMemoryBank(opts: {
        counts?: Record<string, number>;
        failFirst?: boolean;
        items?: Array<Record<string, unknown>>;
    }): void {
        const bus = getPlatformBus();
        let first = true;
        bus.subscribeType(entityAggregateOp.events.REQUESTED, (event) => {
            queueMicrotask(() => {
                if (first && opts.failFirst) {
                    first = false;
                    bus.dispatch(entityAggregateOp.events.FAILED, { message: 'offline' }, { causation_id: event.id, source: 'http' });
                    return;
                }
                bus.dispatch(
                    entityAggregateOp.events.SUCCEEDED,
                    { result: { by_type: opts.counts ?? {}, by_status: {}, by_month: {} } },
                    { causation_id: event.id, source: 'http' },
                );
            });
        });
        bus.subscribeType(entitySearchOp.events.REQUESTED, (event) => {
            queueMicrotask(() => {
                bus.dispatch(
                    entitySearchOp.events.SUCCEEDED,
                    { result: { items: opts.items ?? [], next_cursor: null, has_more: false } },
                    { causation_id: event.id, source: 'http' },
                );
            });
        });
    }

    const FEED_ITEMS: Array<Record<string, unknown>> = [
        {
            entity_id: 'feed-fact-1',
            entity_type: 'fact',
            namespace: 'agent-brain',
            name: 'Deadline preference',
            description: 'Ivan wants the report before Friday noon.',
            created_at: '2026-01-10T10:00:00+00:00',
            updated_at: '2026-01-10T10:00:00+00:00',
        },
        {
            entity_id: 'feed-obs-1',
            entity_type: 'observation',
            namespace: 'agent-brain',
            name: 'Ivan is deadline-driven',
            description: 'Ivan consistently anchors work to hard deadlines.',
            created_at: '2026-01-09T10:00:00+00:00',
            updated_at: '2026-01-09T10:00:00+00:00',
        },
    ];

    async function fixtureWithBank(): Promise<void> {
        await fixture<TestEl>(html`
            <div style="padding:24px;max-width:640px;">
                <flows-agent-memory-resource-editor
                    resourceId="res-memory-1"
                    .resource=${{ ...MEMORY_RESOURCE, config: { namespace: 'agent-brain' } }}
                ></flows-agent-memory-resource-editor>
            </div>
        `);
    }

    it('пульс и лента памяти: живые сущности банка прямо в ноде — с человеческими метками, без memory-only backend', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        mockMemoryBank({
            counts: { fact: 5, observation: 3, mental_model: 2, note: 11 },
            items: FEED_ITEMS,
        });
        await fixtureWithBank();

        // Пульс считает только дистиллированную память — факты, наблюдения, модели;
        // сырые заметки (note) в пульс не входят, это материал extraction, не знание
        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('5 facts');
        }, 'pulse counts rendered', { timeout: 6000 });
        const pulseText = deepText(editor().shadowRoot!);
        expect(pulseText).to.include('5 facts');
        expect(pulseText).to.include('3 observations');
        expect(pulseText).to.include('2 mental models');
        expect(pulseText).to.include('What the agent remembers');

        // Лента: обычные сущности банка с человеческими метками типов — не сырыми ключами графа
        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('Ivan wants the report before Friday noon.');
        }, 'feed items rendered', { timeout: 6000 });
        const feedText = deepText(editor().shadowRoot!);
        expect(feedText).to.include('Deadline preference');
        expect(feedText).to.include('Ivan is deadline-driven');
        const typeChips = Array.from(editor().shadowRoot!.querySelectorAll('.memory-item-type')).map((el) => el.textContent?.trim());
        expect(typeChips).to.include('Fact');
        expect(typeChips).to.include('Observation');
    });

    it('inline-правка памяти в ноде: сохранение уходит обычным entity update NetWorkle — тем же op, что в ленте CRM', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        mockMemoryBank({ counts: { fact: 1 }, items: FEED_ITEMS });
        await fixtureWithBank();

        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('Deadline preference');
        }, 'feed rendered', { timeout: 6000 });

        // Клик по записи раскрывает inline-редактор — править память можно не уходя из редактора агента
        const head = deepQuery(editor().shadowRoot!, '.memory-item-head');
        if (!(head instanceof HTMLElement)) throw new Error('memory item head required');
        head.click();
        await waitUntil(() => deepQuery(editor().shadowRoot!, '.memory-edit-name') !== null, 'edit inputs rendered', { timeout: 6000 });

        const nameField = deepQuery(editor().shadowRoot!, '.memory-edit-name');
        if (!(nameField instanceof HTMLElement) || nameField.shadowRoot === null) throw new Error('edit name field required');
        const nameInput = deepQuery(nameField.shadowRoot, 'input');
        if (!(nameInput instanceof HTMLInputElement)) throw new Error('edit name input required');
        nameInput.value = 'Deadline preference — updated';
        nameInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // Сохранение — обычный crm/entity_update: никакого memory-only редактора
        const updatePayloads: Array<Record<string, unknown>> = [];
        const bus = getPlatformBus();
        bus.subscribeType(entityUpdateOp.events.REQUESTED, (event) => {
            const payload = event.payload as Record<string, unknown>;
            updatePayloads.push(payload);
            queueMicrotask(() => {
                bus.dispatch(
                    entityUpdateOp.events.SUCCEEDED,
                    { result: { entity_id: payload.entity_id } },
                    { causation_id: event.id, source: 'http' },
                );
            });
        });
        const saveButton = deepQuery(editor().shadowRoot!, '.memory-save');
        if (!(saveButton instanceof HTMLElement)) throw new Error('save button required');
        saveButton.click();

        await waitUntil(() => updatePayloads.length > 0, 'entity update dispatched', { timeout: 6000 });
        expect(updatePayloads[0]?.entity_id).to.equal('feed-fact-1');
        expect(updatePayloads[0]?.name).to.equal('Deadline preference — updated');

        // После сохранения редактор закрывается — лента обновилась обычным перезапросом
        await waitUntil(() => deepQuery(editor().shadowRoot!, '.memory-edit-name') === null, 'edit closed after save', { timeout: 6000 });
    });

    it('удаление памяти из ноды: двухшаговое подтверждение уходит обычным entity remove NetWorkle', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        mockMemoryBank({ counts: { fact: 1 }, items: FEED_ITEMS });
        await fixtureWithBank();

        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('Deadline preference');
        }, 'feed rendered', { timeout: 6000 });

        // Первый клик — не удаляет, а спрашивает честно: случайное удаление памяти недопустимо
        const deleteButton = deepQuery(editor().shadowRoot!, '.memory-delete');
        if (!(deleteButton instanceof HTMLElement)) throw new Error('delete button required');
        deleteButton.click();
        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('Really delete?');
        }, 'delete confirm rendered', { timeout: 6000 });

        // Второй клик — обычный remove ресурс-коллекции crm/entities, тот же что в NetWorkle
        const removePayloads: Array<unknown> = [];
        const bus = getPlatformBus();
        bus.subscribeType(entitiesResource.events.REMOVE_REQUESTED, (event) => {
            removePayloads.push(event.payload);
            queueMicrotask(() => {
                bus.dispatch(
                    entitiesResource.events.REMOVED,
                    { entity_id: 'feed-fact-1' },
                    { causation_id: event.id, source: 'http' },
                );
            });
        });
        const confirmButton = deepQuery(editor().shadowRoot!, '.memory-delete-confirm');
        if (!(confirmButton instanceof HTMLElement)) throw new Error('confirm button required');
        confirmButton.click();

        await waitUntil(() => removePayloads.length > 0, 'entity remove dispatched', { timeout: 6000 });
    });
    it('мини-граф памяти в ноде — тот самый crm-mini-graph NetWorkle в режиме шаров: корень новейшей памяти, переключатель вида, полный экран', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        mockMemoryBank({ counts: { fact: 2 }, items: FEED_ITEMS });
        // Мини-граф сам спрашивает influence_graph — обычный графовый op NetWorkle
        const bus = getPlatformBus();
        const seen: Array<Record<string, unknown>> = [];
        bus.subscribeType(influenceGraphOp.events.REQUESTED, (event) => {
            const payload = event.payload as Record<string, unknown>;
            seen.push(payload);
            queueMicrotask(() => {
                bus.dispatch(
                    influenceGraphOp.events.SUCCEEDED,
                    {
                        result: {
                            nodes: [
                                { entity_id: 'feed-fact-1', entity_type: 'fact', name: 'Deadline preference', level: 0 },
                                { entity_id: 'feed-obs-1', entity_type: 'observation', name: 'Ivan is deadline-driven', level: 1 },
                            ],
                            edges: [
                                {
                                    source_entity_id: 'feed-obs-1',
                                    target_entity_id: 'feed-fact-1',
                                    relationship_type: 'supersedes',
                                    weight: 1,
                                },
                            ],
                        },
                    },
                    { causation_id: event.id, source: 'http' },
                );
            });
        });
        await fixtureWithBank();

        // Секция графа отрендерилась с человеческим заголовком — разработчик видит структуру памяти
        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('How memory is connected');
        }, 'graph section rendered', { timeout: 6000 });

        // Встроен тот самый crm-mini-graph NetWorkle: шарики по умолчанию, embed-хром с переключателем вида
        await waitUntil(() => {
            const graph = deepQuery(editor().shadowRoot!, 'crm-mini-graph');
            return graph !== null && (graph as unknown as Record<string, unknown>).entityId === 'feed-fact-1';
        }, 'mini graph received newest memory root', { timeout: 6000 });
        const graph = deepQuery(editor().shadowRoot!, 'crm-mini-graph');
        if (graph === null) throw new Error('crm-mini-graph required');
        const rec = graph as unknown as Record<string, unknown>;
        expect(rec.namespace).to.equal('agent-brain');
        expect(rec.viewMode).to.equal('3d');
        expect(graph.hasAttribute('embed-chrome')).to.equal(true);
        expect(graph.hasAttribute('show-view-mode-toggle')).to.equal(true);

        // Граф запрошен у обычного influence op NetWorkle — корнем новейшая запись памяти
        expect(seen.length).to.be.greaterThan(0);
        const firstSeen = seen[0] as Record<string, unknown> | undefined;
        if (firstSeen === undefined) throw new Error('influence graph request required');
        expect(firstSeen.entity_id).to.equal('feed-fact-1');
        expect(firstSeen.namespace).to.equal('agent-brain');

        // Полноэкранный уход — встроенная кнопка embed-хрома mini-графа: единая, без дублей,
        // после кросс-апп починки NetWorkle живая и вне CRM (полный переход по ссылке workspace)
    });

    it('при отказе загрузки показывает повтор и не выдаёт ошибку за пустой банк', async () => {
        mockMemoryBank({ failFirst: true, counts: {}, items: [] });
        await fixtureWithBank();
        const root = editor().shadowRoot;
        if (!root) throw new Error('memory editor not mounted');
        await waitUntil(() => deepQuery(root, 'platform-empty-state platform-button') !== null, 'retry offered');
        expect(deepText(root)).not.to.include('Memory is empty for now');
        const retry = deepQuery(root, 'platform-empty-state platform-button');
        if (!(retry instanceof HTMLElement)) throw new Error('retry action required');
        retry.click();
        await waitUntil(() => {
            seedCopy();
            return deepText(root).includes('Memory is empty for now');
        }, 'successful empty response', { timeout: 6000 });
    });

    it('пустой банк без памяти: секция графа честно скрыта — нечего показывать', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        mockMemoryBank({ counts: {}, items: [] });
        await fixtureWithBank();
        // Якорь settle: честный пульс пустого банка — загрузка завершена точно
        await waitUntil(() => {
            seedCopy();
            return deepText(editor().shadowRoot!).includes('Memory is empty for now');
        }, 'empty pulse rendered', { timeout: 6000 });

        // Ни графа, ни фальшивого холста: памяти нет — структуры нет, честно и без декораций
        const graph = deepQuery(editor().shadowRoot!, 'crm-mini-graph');
        expect(graph).to.equal(null);
        expect(deepText(editor().shadowRoot!)).to.not.include('How memory is connected');
    });
});
