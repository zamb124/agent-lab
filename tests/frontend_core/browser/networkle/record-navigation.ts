import { expect } from '@open-wc/testing';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';

export function expectRecordNavigation(action: () => void, routeKey: 'entity' | 'note', itemId: string): void {
    const requests: unknown[] = [];
    const stop = getPlatformBus().subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, event => requests.push(event.payload));
    try {
        action();
        expect(requests, 'exactly one navigation per activation').to.have.length(1);
        expect(requests[0]).to.deep.include({ routeKey, params: { itemId } });
    } finally {
        stop();
    }
}
