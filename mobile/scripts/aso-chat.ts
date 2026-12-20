// Только для локальных снимков. Используем ту же страницу и шину, что и мобильные тесты Flows.
import { bootstrapTestBus, resetPlatformState } from '../../tests/frontend_core/browser/helpers/reset.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { flowsResource } from '../../apps/flows/ui/events/resources/flows.resource.js';
import '../../apps/flows/ui/pages/chat-page.js';

export function mount(name: string, locale: string, bundle: Record<string, unknown>) {
    resetPlatformState();
    const bus = bootstrapTestBus({ factories: [flowsResource] });
    bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'demo', name: 'Demo', company_id: 'demo' } });
    bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle });
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'flows' });
    bus.dispatch('flows/flows/list_loaded', { items: [{ flow_id: 'demo', name }] });
    const page = document.createElement('flows-chat-page');
    page.setAttribute('flow-id', 'demo');
    page.setAttribute('branch-id', 'base');
    page.style.cssText = 'display:block;width:100vw;height:100dvh';
    document.body.append(page);
}
