import { expect, waitUntil, elementUpdated } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { selectWorkspaceName } from '@platform/lib/utils/platform-namespace.js';
import type { PlatformSidebarNamespaceSelect } from '@platform/lib/components/layout/platform-sidebar-namespace-select.js';
import { namespacesResource as networkle } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import { namespacesResource as office } from '../../../../apps/office/ui/events/resources/namespaces.resource.js';
import { wikiNamespacesResource as wiki } from '../../../../apps/wiki/ui/events/resources/namespaces.resource.js';
import '../../../../apps/networkle/ui/components/sheets/networkle-workspace-picker-sheet.js';
import '../../../../apps/office/ui/components/sheets/office-workspace-picker-sheet.js';
import '../../../../apps/wiki/ui/components/sheets/wiki-workspace-picker-sheet.js';

const request = platformWs.request;

describe('workspace picker sheets', function () {
    this.timeout(20000);

    afterEach(() => {
        platformWs.request = request;
        document.querySelectorAll('networkle-workspace-picker-sheet, office-workspace-picker-sheet, wiki-workspace-picker-sheet')
            .forEach(node => node.remove());
    });

    for (const service of ['networkle', 'office', 'wiki']) {
        it(`${service} searches across pages and commits the explicit choice once`, async () => {
            resetPlatformState();
            const offsets: number[] = [];
            platformWs.request = async opts => {
                if (opts.type !== `${service}/namespaces/list_requested`) return {};
                const offset = isPlainRecord(opts.payload) ? opts.payload.offset : null;
                if (typeof offset !== 'number') throw new Error('Missing workspace offset');
                offsets.push(offset);
                const items = Array.from({ length: offset === 0 ? 200 : 1 },
                    (_, index) => ({ name: `sales_${index + offset}`, company_id: 'team' }));
                return { items, total: 201, offset, limit: 200 };
            };
            bootstrapTestBus({ factories: [networkle, office, wiki] });
            seedCompanyNamespaceSelection('team', 'sales_0');
            const bus = getPlatformBus();
            const changes: unknown[] = [];
            bus.subscribeType(CoreEvents.UI_NAMESPACE_SELECT_REQUESTED, event => changes.push(event.payload));
            const sheet = document.createElement(`${service}-workspace-picker-sheet`);
            sheet.setAttribute('open', '');
            document.body.append(sheet);
            const picker = () => sheet.shadowRoot?.querySelector<PlatformSidebarNamespaceSelect>('platform-sidebar-namespace-select');
            await waitUntil(() => picker()?.options.length === 201, 'all workspace pages', { timeout: 6000 });
            expect(offsets).to.deep.equal([0, 200]);
            const el = picker()!;
            expect(el.inline).to.be.true;
            expect(Boolean(el.allLabel)).to.equal(service === 'networkle');
            el.query = 'sales_200';
            await elementUpdated(el);
            const rows = el.shadowRoot?.querySelector('platform-menu')?.shadowRoot?.querySelectorAll<HTMLButtonElement>('[data-menu-item]');
            expect(rows?.length).to.equal(1);
            expect(changes).to.deep.equal([]);
            rows![0]!.click();
            await waitUntil(() => selectWorkspaceName(bus.getState()) === 'sales_200');
            expect(changes).to.deep.equal([{ company_id: 'team', selection: 'sales_200' }]);
        });
    }
});
