import { createAsyncOp } from '../index.js';
import { HttpError, httpRequest } from '../http.js';
import { isPlainRecord } from '../payload.js';

export const accountDeletionOp = createAsyncOp<boolean>({
    name: 'frontend/account_deletion_submit',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/public/account-deletion' },
    request: async ({ payload }) => {
        const receipt = await httpRequest({
            method: 'POST',
            url: '/frontend/api/public/account-deletion',
            body: payload,
        });
        if (!isPlainRecord(receipt) || receipt.accepted !== true) {
            throw new HttpError('Account deletion request was not accepted', 0, null);
        }
        return true;
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/account_deletion_submit': typeof accountDeletionOp;
    }
}
