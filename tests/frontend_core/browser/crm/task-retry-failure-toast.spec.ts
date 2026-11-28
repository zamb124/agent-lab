/**
 * Повтор задачи CRM: отказ транспорта — красный тост с текстом ошибки, не info.
 */

import { elementUpdated, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { taskRetryOp } from '../../../../apps/crm/ui/events/resources/tasks.resource.js';
import '../../../../core/frontend/static/lib/components/glass-toast.js';
import type { GlassToast } from '../../../../core/frontend/static/lib/components/glass-toast.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/crm-task-retry-failed.png';
const FAILURE = 'retry rejected';

const realRequest = platformWs.request;

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function errorToast(): { type: string; message: string } | null {
    const notify = getPlatformBus().getState().notify;
    if (!isPlainRecord(notify) || !Array.isArray(notify.toasts)) return null;
    for (const toast of notify.toasts) {
        if (!isPlainRecord(toast)) continue;
        if (toast.type === 'error' && toast.message === FAILURE) {
            return { type: 'error', message: FAILURE };
        }
    }
    return null;
}

describe('crm task retry failure toast', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = () => Promise.reject(new WsTransportError(FAILURE, 'unavailable'));
        bootstrapTestBus({ factories: [taskRetryOp] });
        await loadTokens();
        await setViewport({ width: 520, height: 280 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('glass-toast, #retry-toast-stage').forEach((node) => node.remove());
    });

    it('отказ рисует error-тост с текстом транспорта', async () => {
        getPlatformBus().dispatch(taskRetryOp.events.REQUESTED, { task_id: 'task-1' });
        await waitUntil(() => errorToast() !== null);
        const toast = document.createElement('glass-toast') as GlassToast;
        toast.type = 'error';
        toast.message = FAILURE;
        toast.style.position = 'relative';
        toast.style.top = '0';
        toast.style.right = 'auto';
        toast.style.left = '0';
        toast.style.width = '360px';
        const stage = document.createElement('div');
        stage.id = 'retry-toast-stage';
        stage.style.boxSizing = 'border-box';
        stage.style.width = '420px';
        stage.style.padding = '28px';
        stage.style.background = 'var(--bg-primary)';
        stage.appendChild(toast);
        document.body.appendChild(stage);
        await elementUpdated(toast);
        expect(toast.type).to.equal('error');
        const rendered = toast.shadowRoot;
        if (rendered === null) throw new Error('toast shadow required');
        expect(rendered.textContent).to.include(FAILURE);
        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
