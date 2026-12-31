import { isPlainRecord } from '@platform/lib/events/payload.js';
import { isNativeAppShell } from '@platform/lib/utils/native-app-shell.js';

// Linnex and Linnex Agents expose account information only.
export const billingReadOnly = isNativeAppShell();

export function invoiceDownloadUrl(number: string): string {
    return '/frontend/api/billing/invoices/' + encodeURIComponent(number);
}

export function transferConfirmationUrl(number: string): string {
    return '/frontend/api/platform-billing/transactions/' + encodeURIComponent(number) + '/confirmation';
}

export function canTopup(subscription: unknown): boolean {
    return !billingReadOnly && isPlainRecord(subscription) && (subscription.can_topup === true || subscription.can_invoice === true);
}

export function topupOptions(subscription: unknown) {
    return {
        invoice: isPlainRecord(subscription) && subscription.can_invoice === true,
        card: isPlainRecord(subscription) && subscription.can_topup === true,
        needsReceiptEmail: isPlainRecord(subscription) && subscription.needs_receipt_email === true,
    };
}
