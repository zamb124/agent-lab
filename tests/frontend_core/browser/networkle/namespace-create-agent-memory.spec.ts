/** Two entry points, one namespace creation command. Only the sidebar opens connection instructions. */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { getPlatformNamespaceSidebarSelection } from '@platform/lib/utils/platform-namespace.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import {
    namespacesResource,
    namespaceCreateForm,
    namespaceEditForm,
    namespaceUpdateOp,
    namespaceEditabilityOp,
} from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import {
    templatesResource,
    templateUpdateOp,
    templateSchemaOptionsOp,
    templateTypeUpsertOp,
    templateTypeDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/templates.resource.js';
import { grantsListOp, grantCreateOp, grantRevokeOp, grantItemOp } from '../../../../apps/networkle/ui/events/resources/grants.resource.js';
import { teamSearchFacets } from '../../../../apps/networkle/ui/events/resources/team-search.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/namespace-modal.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-namespace-create-agent-memory.png';
const realRequest = platformWs.request;

const TEMPLATE_ROWS = [
    {
        template_id: 'agent_memory',
        name: 'Agent memory',
        description: 'Agent memory space: facts, observations and mental models backed by evidence.',
        icon: 'ai',
        entity_type_ids: ['fact', 'observation', 'mental_model', 'note', 'task'],
        namespace_ids: [],
        networkle_settings: { agent_memory_bank: true },
    },
    {
        template_id: 'sales',
        name: 'Sales',
        description: 'Sales pipeline: clients, deals, tasks.',
        icon: 'target',
        entity_type_ids: ['client', 'deal', 'task'],
        namespace_ids: [],
    },
];

const FACTORIES = [
    namespacesResource,
    namespaceCreateForm,
    namespaceEditForm,
    namespaceUpdateOp,
    namespaceEditabilityOp,
    templatesResource,
    templateUpdateOp,
    templateSchemaOptionsOp,
    templateTypeUpsertOp,
    templateTypeDeleteOp,
    grantsListOp,
    grantCreateOp,
    grantRevokeOp,
    grantItemOp,
    teamSearchFacets,
];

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

function deepText(root: ParentNode): string {
    let text = root.textContent ?? '';
    for (const el of root.querySelectorAll('*')) {
        if (el instanceof HTMLElement && el.shadowRoot) text += ' ' + deepText(el.shadowRoot);
    }
    return text;
}

function modalRoot(): HTMLElement {
    const modal = document.querySelector('networkle-namespace-modal');
    if (!(modal instanceof HTMLElement)) throw new Error('namespace modal required');
    return modal;
}

describe('namespace create wizard — agent memory bank birth', () => {
    let createPayloads: Array<Record<string, unknown>>;

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/templates/list_requested') {
                return Promise.resolve({ items: TEMPLATE_ROWS, total: 2, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/namespaces/create_requested') {
                createPayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ namespace: 'agent_brain', name: 'agent_brain' });
            }
            if (opts.type.endsWith('/list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedCompanyNamespaceSelection('c-test', 'default');
        seedNetworkle();
        await ensureTokensLoaded();
        createPayloads = [];
    });

    afterEach(async () => {
        platformWs.request = realRequest;
        fixtureCleanup();
        await resetPlatformState();
    });

    it('сайдбар фиксирует шаблон банка и показывает подключение до нажатия Done', async function () {
        this.timeout(15_000);
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.namespace', props: { mode: 'create', templateId: 'agent_memory' },
        });
        await elementUpdated(stack);
        seedNetworkle();
        const wizard = modalRoot().shadowRoot!;
        await waitUntil(() => deepText(wizard).includes(networkleEn.namespace_modal.bank_hint), 'bank template selected');
        expect(wizard.querySelectorAll('.picker-grid platform-picker-card')).to.have.length(0);
        expect(deepText(wizard)).to.include('Create memory bank');
        await submitBank();
        await waitUntil(() => wizard.querySelector('networkle-memory-connect') !== null, 'bank connection instructions');
        expect(wizard.querySelector('[role="status"] code')?.textContent).to.equal('agent_brain');
        const done = wizard.querySelector('.form-footer platform-button');
        if (!(done instanceof HTMLElement)) throw new Error('Done action required');
        expect(done.textContent?.trim()).to.equal(networkleEn.namespace_modal.bank_done);
        done.click();
        await expectClosed();
    });

    it('банк памяти рождается выбором шаблона Agent memory в обычном мастере пространства', async function () {
        this.timeout(15_000);
        await setViewport({ width: 1500, height: 1000 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.namespace',
            props: { mode: 'create' },
        });
        await elementUpdated(stack);

        const text = () => deepText(modalRoot().shadowRoot as unknown as ParentNode);

        // Сетка шаблонов — человеческими именами рядом друг с другом
        await waitUntil(() => text().includes('Agent memory'), 'template grid rendered', { timeout: 8000 });
        // Повторный seed после асинхронных догрузок локали — редьюсер заменяет
        // бандл целиком, поздние LOADED затирают ранний seed (канон harness)
        seedNetworkle();
        await waitUntil(() => text().includes('New namespace'), 'modal header translated', { timeout: 8000 });
        expect(text()).to.include('Sales');

        // Пользователь кликает карточку Agent memory — как в любом мастере
        const cards = [...modalRoot().shadowRoot!.querySelectorAll('.picker-grid platform-picker-card')];
        const grid = modalRoot().shadowRoot!.querySelector('.picker-grid')!;
        const bounds = grid.getBoundingClientRect();
        const rects = cards.map(card => card.getBoundingClientRect());
        expect(Math.max(...rects.map(rect => rect.right))).to.be.closeTo(bounds.right, 1);
        expect(Math.min(...rects.map(rect => rect.left))).to.be.closeTo(bounds.left, 1);
        const memoryCard = cards.find((el) => el.shadowRoot?.textContent?.includes('Agent memory'));
        if (!(memoryCard instanceof HTMLElement)) throw new Error('agent memory template card required');
        const button = memoryCard.shadowRoot?.querySelector('button');
        if (!button) throw new Error('template selection button required');
        button.click();
        await elementUpdated(modalRoot());
        await waitUntil(() => button.getAttribute('aria-pressed') === 'true', 'template card selected', { timeout: 4000 });

        await submitBank(SHOT);
        await expectClosed();
    });

    async function submitBank(screenshot?: string) {
        // Пользователь вводит имя пространства — platform-field шлёт change
        // с detail.value по контракту полей форм платформы
        const nameField = modalRoot().shadowRoot!.querySelector('platform-field');
        if (!(nameField instanceof HTMLElement)) throw new Error('name field required');
        nameField.dispatchEvent(new CustomEvent('change', { detail: { value: 'agent_brain' }, bubbles: true, composed: true }));
        await elementUpdated(modalRoot());

        if (screenshot) {
            const animations = modalRoot().shadowRoot!.getAnimations()
                .filter(animation => animation.effect?.getTiming().iterations !== Infinity);
            await Promise.allSettled(animations.map(animation => animation.finished));
            // Скриншот момента рождения — выбран шаблон, введено имя
            const box = modalRoot().getBoundingClientRect();
            await executeServerCommand('review-screenshot', {
                path: screenshot,
                x: Math.max(0, box.x),
                y: Math.max(0, box.y),
                width: Math.min(box.width, 1280),
                height: Math.min(box.height, 980),
            });
        }

        // Пользователь подтверждает создание внизу мастера
        const createBtn = modalRoot().shadowRoot!.querySelector('[data-form-submit]')?.shadowRoot?.querySelector('button');
        if (!(createBtn instanceof HTMLElement)) throw new Error('create button required');
        createBtn.click();

        // Уходит ОБЫЧНАЯ команда создания пространства — никакого memory-only пути
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 8000 });
        expect(createPayloads).to.have.length(1);
        const created = createPayloads[0];
        if (created === undefined) throw new Error('create payload required');
        expect(created.template_id).to.equal('agent_memory');
        expect(created.name).to.equal('agent_brain');
        await waitUntil(() => getPlatformNamespaceSidebarSelection('c-test') === 'agent_brain', 'new namespace selected');
    }

    async function expectClosed() {
        await waitUntil(() => !document.querySelector('networkle-namespace-modal'), 'creation wizard closed', { timeout: 4000 });
    }
});
