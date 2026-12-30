import { html, nothing } from 'lit';
import { instantMilliseconds, readInstantMilliseconds } from '../utils/instant.js';
import { formatPlatformDate } from '../utils/format-platform-date.js';
import { isPlainRecord } from '../events/payload.js';
import type { Confirmation, Offer } from '../events/wire/frontend.gen.js';
import './fields/platform-field.js';

export function isOffer(value: unknown): value is Offer {
    return isPlainRecord(value) && typeof value.offer_id === 'string' && typeof value.digest === 'string'
        && typeof value.text === 'string' && !!value.text && typeof value.action === 'string'
        && typeof value.expires_at === 'string' && readInstantMilliseconds(value.expires_at) !== null
        && typeof value.adult_label === 'string' && typeof value.authority_label === 'string';
}

export class Agreement {
    adult = false;
    authorized = false;

    constructor(readonly offer: Offer) {}

    watchExpiry(refresh: () => void) {
        return setTimeout(refresh, Math.max(0, instantMilliseconds(this.offer.expires_at) - Date.now() + 100));
    }

    get expired(): boolean {
        return instantMilliseconds(this.offer.expires_at) <= Date.now();
    }

    get ready(): boolean {
        return !this.expired && this.adult
            && (!this.offer.authority_label || this.authorized);
    }

    confirmation(): Confirmation {
        if (!this.ready) throw new Error('Unconfirmed agreement');
        return {
            offer_id: this.offer.offer_id, digest: this.offer.digest,
            adult: this.adult, authorized: this.authorized, accepted: true,
        };
    }

    render(t: (key: string) => string, refresh: () => void, busy: boolean, locale: string) {
        const offer = this.offer;
        const field = (key: 'adult' | 'authorized', label: string) => html`
            <platform-field type="boolean" mode="edit" .value=${this[key]} .label=${label}
                ?disabled=${busy} @change=${(event: CustomEvent<{ value: boolean }>) => {
                    this[key] = event.detail.value === true;
                    refresh();
                }}></platform-field>`;
        return html`
            <div class="agreement">
                <details>
                    <summary>${t('agreement.show')}</summary>
                    <div class="agreement-text" tabindex="0">${offer.text}</div>
                </details>
                <a href="/policy" target="_blank" rel="noopener noreferrer">${t('agreement.privacy')}</a>
                ${this.expired
                    ? html`<span role="status">${t('agreement.expired')}</span>` : html`
                    <span>${t('agreement.expires')} <time datetime=${offer.expires_at}>${formatPlatformDate(offer.expires_at, locale, {
                        day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', timeZoneName: 'short',
                    })}</time></span>
                    ${field('adult', offer.adult_label)}
                    ${offer.authority_label ? field('authorized', offer.authority_label) : nothing}
                `}
            </div>
        `;
    }
}
