/**
 * Банки памяти агентов — отдельная секция сайдбара NetWorkle.
 *
 * Проверка глазами обычного пользователя: если в компании есть пространство,
 * помеченное как память агента (шаблон agent_memory), оно видно в сайдбаре
 * отдельной группой «Agent memory» — не смешанное с отделами в выпадающем
 * списке. Человек заходит в память агента тем же экраном NetWorkle, что
 * и в свои рабочие пространства.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { syncSupportResolveOp } from '@platform/lib/events/resources/sync-support.resource.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import type { PlatformSidebarNamespaceSelect } from '@platform/lib/components/layout/platform-sidebar-namespace-select.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import { namespacesResource } from '../../../../apps/crm/ui/events/resources/namespaces.resource.js';
import { entityTypesResource } from '../../../../apps/crm/ui/events/resources/entity-types.resource.js';
import '../../../../apps/crm/ui/components/crm-sidebar.js';

const SHOT = '/tmp/crm-sidebar-memory-banks.png';
const realRequest = platformWs.request;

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

describe('crm sidebar memory banks section', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = (opts) => {
            if (opts.type === 'crm/namespaces/list_requested') {
                return Promise.resolve({
                    items: [
                        { name: 'sales', title: 'Sales', crm_settings: {} },
                        {
                            name: 'agent-brain',
                            title: 'Agent brain',
                            crm_settings: { agent_memory_bank: true },
                        },
                    ],
                    total: 2,
                    limit: 200,
                    offset: 0,
                });
            }
            if (opts.type === 'crm/entity_types/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({ factories: [syncSupportResolveOp, namespacesResource, entityTypesResource] });
        seedCrm();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('банк памяти виден отдельной секцией, а в списке отделов его нет', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <crm-sidebar style="display:block;width:280px;"></crm-sidebar>
            </div>
        `);
        seedCrm();
        await waitUntil(() => {
            const sidebar = document.querySelector('crm-sidebar');
            const text = sidebar instanceof HTMLElement ? sidebar.shadowRoot?.textContent ?? '' : '';
            return text.includes('Agent memory') && text.includes('Agent brain');
        }, 'memory bank section rendered', { timeout: 4000 });

        const sidebar = document.querySelector('crm-sidebar');
        if (!(sidebar instanceof HTMLElement) || !sidebar.shadowRoot) throw new Error('sidebar required');
        const text = sidebar.shadowRoot.textContent ?? '';

        // Секция «Agent memory» есть и несёт банк по имени
        expect(text).to.include('Agent memory');
        expect(text).to.include('Agent brain');
        const picker = sidebar.shadowRoot.querySelector<PlatformSidebarNamespaceSelect>('platform-sidebar-namespace-select');
        expect(picker?.options.map(item => item.name)).to.deep.equal(['sales']);

        // Скриншот секции памяти для визуальной проверки
        const titles = Array.from(sidebar.shadowRoot.querySelectorAll('.nav-title'));
        const memoryTitle = titles.find((el) => (el.textContent ?? '').includes('Agent memory'));
        if (!(memoryTitle instanceof HTMLElement)) throw new Error('memory section title required');
        const section = memoryTitle.parentElement;
        if (!(section instanceof HTMLElement)) throw new Error('memory section required');
        const box = section.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(30);
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x - 16),
            y: Math.max(0, box.y - 16),
            width: box.width + 32,
            height: box.height + 32,
        });
        void stage;
    });
});
