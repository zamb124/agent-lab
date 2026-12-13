/**
 * Единый справочник типов триггера: иконка platform-icon и semantic tokens.
 */

export const TRIGGER_TYPES = Object.freeze([
    { id: 'telegram', icon: 'send', color: 'var(--info)', bg: 'var(--info-bg)', nameKey: 'trigger_editor_modal.type_telegram', descKey: 'trigger_editor_modal.type_telegram_desc' },
    { id: 'cron', icon: 'clock', color: 'var(--warning)', bg: 'var(--warning-bg)', nameKey: 'trigger_editor_modal.type_cron', descKey: 'trigger_editor_modal.type_cron_desc' },
    { id: 'webhook', icon: 'globe', color: 'var(--accent)', bg: 'var(--accent-subtle)', nameKey: 'trigger_editor_modal.type_webhook', descKey: 'trigger_editor_modal.type_webhook_desc' },
    { id: 'email', icon: 'mail', color: 'var(--error)', bg: 'var(--error-bg)', nameKey: 'trigger_editor_modal.type_email', descKey: 'trigger_editor_modal.type_email_desc' },
    { id: 'platform_event', icon: 'zap', color: 'var(--accent-secondary)', bg: 'color-mix(in srgb, var(--accent-secondary) 18%, transparent)', nameKey: 'trigger_editor_modal.type_platform_event', descKey: 'trigger_editor_modal.type_platform_event_desc' },
]);

export function getTriggerTypeRowVisual(id: string) {
    const found = TRIGGER_TYPES.find((t) => t.id === id);
    if (!found) throw new Error(`flows: unsupported trigger type ${id}`);
    return { icon: found.icon, wrapBg: found.bg, wrapFg: found.color };
}
