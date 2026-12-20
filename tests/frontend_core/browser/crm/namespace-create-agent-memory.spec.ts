/**
 * Рождение банка памяти через обычный мастер создания пространства NetWorkle.
 *
 * Глазами обычного пользователя: чтобы у агента появилась память, не нужно
 * ничего специального — ни отдельного раздела, ни особой кнопки «подключить
 * память». Пользователь открывает тот же мастер создания пространства, из
 * которого рождаются пространства продаж и проектов, выбирает в сетке
 * шаблонов карточку «Agent memory», даёт пространству имя — и нажимает
 * Create. Банк памяти рождается обычным пространством графа NetWorkle,
 * потому что память и рабочий граф — одно и то же.
 *
 * Проверяет как wire, так и UI:
 *   - карточка «Agent memory» выбирается в сетке шаблонов человеческим именем;
 *   - имя пространства вводится в обычное поле мастера;
 *   - submit уходит командой создания пространства с template_id=agent_memory —
 *     никакого отдельного memory-only пути создания не существует.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { getPlatformNamespaceSidebarSelection } from '@platform/lib/utils/platform-namespace.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import {
    namespacesResource,
    namespaceCreateForm,
    namespaceEditForm,
    namespaceUpdateOp,
    namespaceEditabilityOp,
} from '../../../../apps/crm/ui/events/resources/namespaces.resource.js';
import {
    templatesResource,
    templateUpdateOp,
    templateSchemaOptionsOp,
    templateTypeUpsertOp,
    templateTypeDeleteOp,
} from '../../../../apps/crm/ui/events/resources/templates.resource.js';
import { grantsListOp, grantCreateOp, grantRevokeOp, grantItemOp } from '../../../../apps/crm/ui/events/resources/grants.resource.js';
import { teamSearchFacets } from '../../../../apps/crm/ui/events/resources/team-search.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/crm/ui/modals/namespace-modal.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/crm-namespace-create-agent-memory.png';
const realRequest = platformWs.request;

const TEMPLATE_ROWS = [
    {
        template_id: 'agent_memory',
        name: 'Agent memory',
        description: 'Agent memory space: facts, observations and mental models backed by evidence.',
        icon: 'ai',
        entity_type_ids: ['fact', 'observation', 'mental_model', 'note', 'task'],
        namespace_ids: [],
        crm_settings: { agent_memory_bank: true },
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

function seedCrm() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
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
    const modal = document.querySelector('crm-namespace-modal');
    if (!(modal instanceof HTMLElement)) throw new Error('namespace modal required');
    return modal;
}

describe('namespace create wizard — agent memory bank birth', () => {
    let createPayloads: Array<Record<string, unknown>>;

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = (opts) => {
            if (opts.type === 'crm/templates/list_requested') {
                return Promise.resolve({ items: TEMPLATE_ROWS, total: 2, limit: 200, offset: 0 });
            }
            if (opts.type === 'crm/namespaces/create_requested') {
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
        seedCrm();
        await ensureTokensLoaded();
        createPayloads = [];
    });

    afterEach(async () => {
        platformWs.request = realRequest;
        fixtureCleanup();
        await resetPlatformState();
    });

    it('банк памяти рождается выбором шаблона Agent memory в обычном мастере пространства', async function () {
        this.timeout(15_000);
        await setViewport({ width: 1500, height: 1000 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'crm.namespace',
            props: { mode: 'create' },
        });
        await elementUpdated(stack);

        const text = () => deepText(modalRoot().shadowRoot as unknown as ParentNode);

        // Сетка шаблонов — человеческими именами рядом друг с другом
        await waitUntil(() => text().includes('Agent memory'), 'template grid rendered', { timeout: 8000 });
        // Повторный seed после асинхронных догрузок локали — редьюсер заменяет
        // бандл целиком, поздние LOADED затирают ранний seed (канон harness)
        seedCrm();
        await waitUntil(() => text().includes('New namespace'), 'modal header translated', { timeout: 8000 });
        expect(text()).to.include('Sales');

        // Пользователь кликает карточку Agent memory — как в любом мастере
        const cards = [...modalRoot().shadowRoot!.querySelectorAll('.template-card')];
        const memoryCard = cards.find((el) => el.textContent?.includes('Agent memory'));
        if (!(memoryCard instanceof HTMLElement)) throw new Error('agent memory template card required');
        memoryCard.click();
        await elementUpdated(modalRoot());
        await waitUntil(() => memoryCard.classList.contains('active'), 'template card selected', { timeout: 4000 });

        // Пользователь вводит имя пространства — platform-field шлёт change
        // с detail.value по контракту полей форм платформы
        const nameField = modalRoot().shadowRoot!.querySelector('platform-field');
        if (!(nameField instanceof HTMLElement)) throw new Error('name field required');
        nameField.dispatchEvent(new CustomEvent('change', { detail: { value: 'agent_brain' }, bubbles: true, composed: true }));
        await elementUpdated(modalRoot());

        const animations = modalRoot().shadowRoot!.getAnimations()
            .filter(animation => animation.effect?.getTiming().iterations !== Infinity);
        await Promise.allSettled(animations.map(animation => animation.finished));
        // Скриншот момента рождения — выбран шаблон, введено имя
        const box = modalRoot().getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1280),
            height: Math.min(box.height, 980),
        });

        // Пользователь нажимает Create — иконка сохранения в шапке мастера
        const createBtn = modalRoot().shadowRoot!.querySelector('button.header-save-btn');
        if (!(createBtn instanceof HTMLElement)) throw new Error('create button required');
        createBtn.click();

        // Уходит ОБЫЧНАЯ команда создания пространства — никакого memory-only пути
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 8000 });
        const created = createPayloads[0];
        if (created === undefined) throw new Error('create payload required');
        expect(created.template_id).to.equal('agent_memory');
        expect(created.name).to.equal('agent_brain');
        await waitUntil(() => getPlatformNamespaceSidebarSelection('c-test') === 'agent_brain', 'new namespace selected');
        await waitUntil(() => !document.querySelector('crm-namespace-modal'), 'creation wizard closed', { timeout: 4000 });
    });
});
