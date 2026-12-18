import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { expect } from '../helpers/render.js';

describe('Flow UI assistant name', () => {
    it('resolves the name before the catalog arrives and never reuses a previous identity', () => {
        const view = new PlatformFlowUI();
        const document = { start_page_id: 'main', pages: [{ page_id: 'main', title: 'Диалог', blocks: [] }] };
        const flow_identity = { title: '  Возвраты  ' };
        expect(view.assistantName).to.equal('');
        view.store.setInterface({ document, flow_identity });
        expect(view.assistantName).to.equal('Возвраты');
        view.store.setInterface({ document, flow_identity, look: { assistant_title: 'Проверка заказа' } });
        expect(view.assistantName).to.equal('Проверка заказа');
        view.assistantTitle = 'Поддержка';
        expect(view.assistantName).to.equal('Поддержка');
        view.assistantTitle = '';
        view.store.setInterface({ document });
        expect(view.assistantName).to.equal('');
    });
});
