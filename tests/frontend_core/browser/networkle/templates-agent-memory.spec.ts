/**
 * Шаблон «Agent memory» в каталоге шаблонов NetWorkle — точка рождения банка памяти.
 *
 * Глазами обычного пользователя: память агента не создаётся какой-то особой
 * кнопкой или отдельным разделом. В каталоге шаблонов пространств — рядом с
 * шаблонами для продаж, проектов и поддержки — лежит шаблон «Agent memory».
 * Из него рождается обычное пространство графа, просто с типами сущностей
 * памяти: факт, наблюдение, ментальная модель. Пользователь видит его в том же
 * списке, с тем же оформлением карточки — и это доказывает: банк памяти —
 * обычное пространство NetWorkle, а не сторонний сервис.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { shot } from '../helpers/screenshot.js';
import { setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import {
    templatesResource,
    templateUpdateOp,
    templateSchemaOptionsOp,
    templateTypeUpsertOp,
    templateTypeDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/templates.resource.js';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/templates-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-templates-agent-memory.png';
const realRequest = platformWs.request;

const TEMPLATE_ROWS = [
    {
        template_id: 'agent_memory',
        name: 'Agent memory',
        description: 'Пространство памяти агента: факты, наблюдения и ментальные модели с доказательствами.',
        icon: 'ai',
        entity_type_ids: ['fact', 'observation', 'mental_model', 'note', 'task'],
        namespace_ids: [],
        networkle_settings: { agent_memory_bank: true },
        types: [
            {
                type_id: 'fact',
                name: 'Fact',
                description: 'Подтверждённый факт о мире или опыте агента.',
                icon: 'pin',
                color: '#4ade80',
                required_fields: {},
                optional_fields: {},
            },
            {
                type_id: 'observation',
                name: 'Observation',
                description: 'Устойчивое наблюдение с доказательствами.',
                icon: 'sparkle',
                color: '#fbbf24',
                required_fields: {},
                optional_fields: {},
            },
            {
                type_id: 'mental_model',
                name: 'Mental model',
                description: 'Модель мышления человека: ответ на конкретный вопрос своими словами.',
                icon: 'book-open',
                color: '#2563eb',
                required_fields: { question: { label: 'Вопрос' } },
                optional_fields: { answer: { label: 'Ответ' } },
            },
        ],
    },
    {
        template_id: 'sales',
        name: 'Sales',
        description: 'Воронка продаж: клиенты, сделки, задачи.',
        icon: 'target',
        entity_type_ids: ['client', 'deal', 'task'],
    },
    {
        template_id: 'support',
        name: 'Support',
        description: 'Поддержка: обращения, клиенты, решения.',
        icon: 'help',
        entity_type_ids: ['ticket', 'client'],
    },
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

describe('networkle templates — agent memory template card', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/templates/list_requested') {
                return Promise.resolve({ items: TEMPLATE_ROWS, total: 3, limit: 200, offset: 0 });
            }
            if (opts.type.endsWith('list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/templates/schema_options_requested') {
                return Promise.resolve({});
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [
                templatesResource,
                namespacesResource,
                templateUpdateOp,
                templateSchemaOptionsOp,
                templateTypeUpsertOp,
                templateTypeDeleteOp,
            ],
        });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 1400 });
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('шаблон «Agent memory» лежит в общем каталоге рядом с рабочими шаблонами человеческими именами', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="height:100dvh;box-sizing:border-box;padding:var(--space-4);">
                <networkle-templates-page style="display:block;height:100%;"></networkle-templates-page>
            </div>
        `);
        seedNetworkle();

        await waitUntil(() => {
            const page = document.querySelector('networkle-templates-page');
            const text = page instanceof HTMLElement ? page.shadowRoot?.textContent ?? '' : '';
            return text.includes('Agent memory');
        }, 'agent memory template rendered', { timeout: 6000 });

        const page = document.querySelector('networkle-templates-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('templates page required');
        const createTemplateButton = page.shadowRoot.querySelector('.panel-header > platform-button')?.shadowRoot?.querySelector('button');
        if (!createTemplateButton) throw new Error('Missing template action');
        expect(getComputedStyle(createTemplateButton).borderRadius).to.equal('9999px');
        const text = page.shadowRoot.textContent ?? '';

        // Шаблон памяти — в общем списке рядом с рабочими шаблонами, человеческими именами
        expect(text).to.include('Agent memory');
        expect(text).to.include('Sales');
        expect(text).to.include('Support');
        expect(text).to.include('Пространство памяти агента');

        // Карточка памяти несёт настоящую SVG-иконку ai, не пустую плашку
        const cards = [...page.shadowRoot.querySelectorAll('.tpl-card')];
        const memoryCard = cards.find((card) => card.textContent?.includes('Agent memory'));
        expect(memoryCard, 'memory template card present').to.not.equal(undefined);
        await waitUntil(() => {
            const iconEl = memoryCard?.querySelector('platform-icon');
            return Boolean(iconEl instanceof HTMLElement && iconEl.shadowRoot?.querySelector('svg'));
        }, 'agent memory template icon svg loaded', { timeout: 4000 });

        const box = memoryCard!.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(40);
        await shot(stage, SHOT);
    });
});
