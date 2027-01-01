import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { css, html, nothing } from 'lit';
import type { PropertyValues } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { browserTimeZone } from '@platform/lib/utils/format-platform-date.js';
import type { ResponsePolicy, WorkQueue } from '@platform/lib/events/wire/worktracker.gen.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-button.js';

function initialPolicy(): ResponsePolicy {
    return {
        enabled: false, timezone: browserTimeZone(), weekdays: [0, 1, 2, 3, 4], starts: '09:00', ends: '18:00',
        days_off: [], operator_ids: [], first_minutes: 60, next_minutes: 30,
    };
}

export class WorktrackerResponsePolicy extends PlatformElement {
    static i18nNamespace = 'worktracker';
    static override properties = {
        queue: {attribute: false}, members: {attribute: false}, busy: {type: Boolean},
        draft: {state: true}, holidays: {state: true}, invalid: {state: true},
    };
    static override styles = [PlatformElement.styles, css`
        :host { display: block; }
        details { padding: var(--space-4); border: 1px solid var(--border-subtle); border-radius: var(--radius-lg); }
        summary { font-weight: var(--font-semibold); cursor: pointer; }
        p { color: var(--text-secondary); font-size: var(--text-sm); }
        .line { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-block: var(--space-3); }
        .week { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: var(--space-1); }
        .week platform-button { min-width: 0; --platform-command-padding: var(--space-1); }
        .fields { display: grid; ${responsiveColumns('auto-fit', 12, 'rem')} gap: var(--space-3); }
        [aria-pressed=true] { background: var(--glass-tint-subtle); }
        [role=alert] { color: var(--error); }
    `];
    declare queue: WorkQueue;
    declare members: string[];
    declare busy: boolean;
    declare draft: ResponsePolicy;
    declare holidays: string;
    declare invalid: boolean;

    override willUpdate(changes: PropertyValues<this>) {
        super.willUpdate(changes);
        const previous = changes.get('queue');
        if (!previous && this.draft) return;
        if (previous?.work_queue_id === this.queue.work_queue_id && previous?.updated_at === this.queue.updated_at) return;
        this.draft = this.queue.response_policy ?? initialPolicy();
        this.holidays = this.draft.days_off?.join(', ') ?? '';
        this.invalid = false;
    }

    private change(patch: Partial<ResponsePolicy>) {
        this.draft = {...this.draft, ...patch};
        this.invalid = false;
    }

    private field(key: 'timezone' | 'starts' | 'ends' | 'first_minutes' | 'next_minutes' | 'days_off') {
        const numeric = key === 'first_minutes' || key === 'next_minutes';
        return html`<platform-field mode="edit" type=${numeric ? 'integer' : 'string'}
            .label=${this.t('duty.' + key)} .value=${key === 'days_off' ? this.holidays : this.draft[key]}
            @change=${(event: CustomEvent<{value: string | number}>) => {
                if (key === 'days_off') this.holidays = String(event.detail.value);
                else this.change({[key]: numeric ? Number(event.detail.value) : String(event.detail.value)});
            }}></platform-field>`;
    }

    private save() {
        const p = this.draft;
        const days = this.holidays.split(',').map(d => d.trim()).filter(Boolean);
        this.invalid = !p.weekdays.length || !p.timezone
            || ![p.starts, p.ends].every(value => /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(value))
            || ![p.first_minutes, p.next_minutes].every(value => Number.isInteger(value) && value >= 1 && value <= 1440)
            || days.some(day => !/^\d{4}-\d{2}-\d{2}$/.test(day));
        if (this.invalid || this.busy) return;
        this.dispatchEvent(new CustomEvent<ResponsePolicy>('save', {
            detail: {...p, days_off: [...new Set(days)]},
        }));
    }

    override render() {
        const p = this.draft;
        const operators = p.operator_ids ?? [];
        return html`<details>
            <summary>${this.t('duty.title')} · ${p.enabled ? p.timezone : this.t('duty.off')}</summary>
            <p>${this.t('duty.hint')}</p>
            <div class="line"><platform-button toolbar variant="ghost" aria-pressed=${String(p.enabled)}
                @click=${() => this.change({enabled: !p.enabled})}>${this.t(p.enabled ? 'duty.disable' : 'duty.enable')}</platform-button></div>
            ${p.enabled ? html`
                <div class="line week">${[0, 1, 2, 3, 4, 5, 6].map(day => {
                    const active = p.weekdays.includes(day);
                    return html`<platform-button toolbar block variant=${active ? 'primary' : 'ghost'} aria-pressed=${String(active)}
                        @click=${() => this.change({weekdays: active ? p.weekdays.filter(d => d !== day) : [...p.weekdays, day]})}>
                        ${this.t('duty.day' + day)}
                    </platform-button>`;
                })}</div>
                <div class="fields">
                    ${this.field('starts')}${this.field('ends')}${this.field('timezone')}
                    ${this.field('first_minutes')}${this.field('next_minutes')}${this.field('days_off')}
                </div>
                <p>${this.t('duty.operators')}</p>
                <div class="line">${[...new Set([...this.members, ...operators])].map(id => {
                    const active = operators.includes(id);
                    return html`<platform-button toolbar variant=${active ? 'primary' : 'ghost'} aria-pressed=${String(active)}
                        @click=${() => this.change({operator_ids: active ? operators.filter(uid => uid !== id) : [...operators, id]})}>
                        <platform-user-chip user-id=${id} size="sm" .interactive=${false}></platform-user-chip>
                    </platform-button>`;
                })}</div>` : nothing}
            ${this.invalid ? html`<p role="alert">${this.t('duty.invalid')}</p>` : nothing}
            <platform-button class="save" ?disabled=${this.busy} @click=${this.save}>${this.t('duty.save')}</platform-button>
        </details>`;
    }
}
customElements.define('worktracker-response-policy', WorktrackerResponsePolicy);
