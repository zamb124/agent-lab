import { createAsyncOp } from '@platform/lib/events/index.js';
import { httpRequest } from '@platform/lib/events/http.js';

// Use POST so a pasted payment purpose does not appear in URLs or access logs.
const endpoint = '/frontend/api/platform-billing/transactions';
export const ledgerSearchOp = createAsyncOp({
    name: 'frontend/admin_billing_transactions',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/platform-billing/transactions' },
    request: ({payload}) => httpRequest({method: 'POST', url: endpoint, body: payload}),
});

export const ledgerReconcileOp = createAsyncOp({
    name: 'frontend/admin_billing_reconcile',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/platform-billing/transactions/reconcile' },
    request: ({payload}) => httpRequest({method: 'POST', url: endpoint + '/reconcile', body: payload}),
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/admin_billing_transactions': typeof ledgerSearchOp;
        'frontend/admin_billing_reconcile': typeof ledgerReconcileOp;
    }
}
