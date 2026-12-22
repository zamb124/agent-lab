import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';

export type MemoryPulse = Record<string, number> | 'failed' | null;

const categories = [['fact', 'fact'], ['observation', 'observation'], ['mental_model', 'model']] as const;

/** Both the collapsed resource and the feed distinguish a failed read from an empty bank. */
class FlowsMemoryStatus extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties = {
        pulse: { attribute: false }, compact: { type: Boolean },
    };
    declare pulse: MemoryPulse;
    declare compact: boolean;
    static override styles = [PlatformElement.styles, css`
        :host { color: var(--text-secondary); font-size: var(--text-sm); }
        :host(:not([compact])) { display: block; margin-bottom: var(--space-2); }
        [role="alert"] { color: var(--error); }
        platform-button { margin-inline-start: var(--space-2); }
    `];

    override render() {
        const pulse = this.pulse;
        if (pulse === 'failed') return html`
            <span role="alert">${this.t('agent_memory_resource_editor.pulse_failed')}</span>
            <platform-button density="compact" variant="secondary" @click=${() => this.emit('retry')}>
                ${this.t('flows_sidebar.retry')}
            </platform-button>`;
        if (!pulse) return html`<span role="status">${this.t('agent_memory_resource_editor.pulse_loading')}</span>`;
        const rules = new Intl.PluralRules(this.platformLocale);
        const parts: string[] = [];
        for (const [type, key] of categories) {
            const count = pulse[type] ?? 0;
            if (count <= 0) continue;
            const form = rules.select(count);
            const suffix = form === 'one' || form === 'few' ? form : 'many';
            parts.push(`${count} ${this.t(`agent_memory_resource_editor.plural_${key}_${suffix}`)}`);
        }
        const empty = this.compact ? 'llm_node_editor.memory_status_pending' : 'agent_memory_resource_editor.pulse_empty';
        return html`<span class="memory-pulse-line" role="status">${parts.join(' · ') || this.t(empty)}</span>`;
    }
}
customElements.define('flows-memory-status', FlowsMemoryStatus);
