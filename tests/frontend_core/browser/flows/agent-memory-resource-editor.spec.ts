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
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import '@platform/lib/components/fields/platform-field.js';
import '../../../../apps/flows/ui/components/resources/flows-agent-memory-resource-editor.js';
import { namespaceEnsureOp, namespacesResource } from '../../../../apps/crm/ui/events/resources/namespaces.resource.js';

const SHOT = '/tmp/flows-agent-memory-resource-editor.png';

function seedCopy(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, flows: flowsEn, platform: platformEn } },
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
        bootstrapTestBus({ factories: [namespaceEnsureOp, namespacesResource] });
        seedCopy();
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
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

        // Кадр редактора с переходом — доказательство нативного UX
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
        expect(types.filter((t) => t === 'boolean').length).to.equal(2);

        // Подписи человеческие — разработчик читает смысл, а не ключи конфига
        const allText = deepText(editor().shadowRoot!);
        expect(allText).to.include('Memory depth');
        expect(allText).to.include('Memory size in context');
        expect(allText).to.include('Forget older than');
        expect(allText).to.include('Remember conversations');
        expect(allText).to.include('Show sources');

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
});
