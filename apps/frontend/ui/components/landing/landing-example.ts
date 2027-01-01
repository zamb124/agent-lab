import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import { resolveDocumentationHref } from '@platform/lib/utils/documentation-url.js';
import { trackPublicGoal } from '../../_helpers/public-analytics.js';
import { landingStoryStyles } from './landing-story.styles.js';

export class LandingExample extends PlatformElement {
    static i18nNamespace = 'landing';
    static override properties = {
        sunday: { state: true },
        changeAddress: { state: true },
    };
    declare private sunday: boolean;
    declare private changeAddress: boolean;

    constructor() {
        super();
        this.sunday = false;
        this.changeAddress = false;
    }

    static override styles = [PlatformElement.styles, landingStoryStyles, css`
        .example {
            margin-top: var(--space-8);
            display: grid;
            grid-template-columns: minmax(0, 1fr) minmax(0, 1.12fr);
            gap: clamp(24px, 5vw, 72px);
            align-items: center;
        }
        h3 { margin-bottom: var(--space-3); }
        .choices { display: flex; flex-wrap: wrap; gap: var(--space-2); margin: var(--space-4) 0 var(--space-6); }
        button {
            cursor: pointer;
            font: inherit;
            font-size: var(--text-ui);
            text-align: start;
            color: inherit;
            min-height: 44px;
            padding: 9px 16px;
            border: 1px solid var(--marketing-cosmic-line-strong);
            border-radius: var(--radius-full);
            background: var(--marketing-cosmic-glass);
        }
        button:hover, button[aria-pressed=true] { border-color: var(--marketing-cosmic-cyan); }
        button[aria-pressed=true] { background: var(--marketing-cosmic-cyan); color: var(--marketing-cosmic-bg); }
        .chat {
            border-radius: var(--radius-xl);
            border: 1px solid var(--marketing-cosmic-panel-border);
            background: var(--marketing-cosmic-panel-bg);
            padding: clamp(16px, 3vw, 32px);
            display: grid;
            gap: var(--space-4);
        }
        .message {
            max-width: 86%;
            border-radius: var(--radius-lg) var(--radius-lg) var(--radius-lg) var(--radius-2xs);
            padding: var(--space-4);
            background: var(--marketing-cosmic-glass-strong);
        }
        .customer {
            justify-self: end;
            border-radius: var(--radius-lg) var(--radius-lg) var(--radius-2xs) var(--radius-lg);
            background: color-mix(in srgb, var(--marketing-cosmic-cyan) 13%, transparent);
        }
        .source .kicker { display: block; margin-bottom: var(--space-1); }
        .source { padding-top: var(--space-4); border-top: 1px solid var(--marketing-cosmic-line-strong); }
        .message .note { display: block; margin-bottom: var(--space-1); }
        .chat { margin-bottom: var(--space-4); }
        details { border-top: 1px solid var(--marketing-cosmic-line-strong); }
        .try { margin-top: var(--space-5); }
        .try[open] { padding-bottom: var(--space-5); }
        .checks {
            display: grid;
            ${responsiveColumns('auto-fit', 22, 'rem')}
            gap: var(--space-5);
            margin: var(--space-4) 0;
        }
        .checks > div {
            padding: var(--space-4) var(--space-5);
            border-inline-start: 3px solid var(--marketing-cosmic-cyan);
            background: var(--marketing-cosmic-panel-bg);
        }
        .checks dt { user-select: all; }
        .checks dd { margin: var(--space-3) 0 0; }
        summary {
            padding-block: var(--space-4);
            cursor: pointer;
            color: var(--marketing-cosmic-cyan);
            font-weight: 550;
            font-size: 1.12rem;
        }
        .prompt {
            user-select: all;
            white-space: pre-line;
            padding: var(--space-4) var(--space-5);
            border-inline-start: 3px solid var(--marketing-cosmic-cyan);
            background: var(--marketing-cosmic-panel-bg);
            max-width: 76ch;
            margin-bottom: var(--space-4);
        }
        .guide { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3) var(--space-5); }
        .guide a { padding-block: var(--space-3); }
        .guide platform-button { max-width: 100%; margin-top: var(--space-4); }
        @media (max-width: 800px) {
            .example { grid-template-columns: 1fr; margin-top: var(--space-5); gap: 0; }
            h3 { font-size: 1rem; margin-bottom: 0; }
            .choices { margin: var(--space-2) 0 var(--space-4); }
            button { font-size: var(--text-sm); padding: 8px 12px; }
            .message { padding: var(--space-3); font-size: 0.95rem; }
            .chat { gap: var(--space-3); padding: var(--space-3); }
        }
    `];

    private _setSchedule(sunday: boolean) {
        if (this.sunday === sunday) return;
        this.sunday = sunday;
        trackPublicGoal('landing_rule_change');
    }

    override render() {
        const question = this.changeAddress ? 'address' : 'delivery';
        const schedule = this.sunday ? 'open' : 'closed';
        const answer = this.changeAddress ? 'handoff' : schedule;
        const rule = this.t('example.rule_' + schedule);
        const exception = this.t('example.exception');
        const instructions = [
            this.t('example.role'),
            rule + ' ' + this.t('example.delivery_instruction'),
            exception + ' ' + this.t('example.handoff_instruction'),
        ].join('\n\n');
        const docs = resolveDocumentationHref('/documentation/', { locale: this.platformLocale });
        return html`
            <p class="kicker">${this.t('example.kicker')}</p>
            <h2>${this.t('example.title')}</h2>
            <div class="example">
                <div>
                    <h3 id="hours">${this.t('example.hours')}</h3>
                    <div class="choices" role="group" aria-labelledby="hours">
                        <button type="button" aria-pressed=${!this.sunday} @click=${() => this._setSchedule(false)}>${this.t('example.weekdays')}</button>
                        <button type="button" aria-pressed=${this.sunday} @click=${() => this._setSchedule(true)}>${this.t('example.weekend')}</button>
                    </div>
                    <h3 id="question">${this.t('example.question')}</h3>
                    <div class="choices" role="group" aria-labelledby="question">
                        <button type="button" aria-pressed=${!this.changeAddress} @click=${() => { this.changeAddress = false; }}>${this.t('example.delivery')}</button>
                        <button type="button" aria-pressed=${this.changeAddress} @click=${() => { this.changeAddress = true; }}>${this.t('example.address')}</button>
                    </div>
                </div>
                <div class="chat" aria-live="polite" aria-atomic="true">
                    <p class="message customer"><span class="note">${this.t('example.buyer')}</span>${this.t('example.ask_' + question)}</p>
                    <p class="message"><span class="note">${this.t('example.agent')}</span>${this.t('example.reply_' + answer)}</p>
                    <p class="source"><span class="kicker">${this.t('example.source')}</span> ${rule} ${exception}</p>
                </div>
            </div>
            <p class="note">${this.t('example.disclosure')}</p>
            <details class="try">
                <summary>${this.t('example.take')}</summary>
                <p class="prompt" dir="auto">${instructions}</p>
                <p class="note">${this.t('example.setup')}</p>
                <div class="guide">
                    <platform-button variant="secondary" icon="copy" aria-label=${this.t('example.copy')}
                        @click=${() => this.copyToClipboard(instructions, {
                            success_i18n_key: 'landing:example.copied',
                            error_i18n_key: 'landing:example.copy_failed',
                        })}></platform-button>
                </div>
            </details>
            <details class="practice">
                <summary>${this.t('example.practice')}</summary>
                <p class="note">${this.t('example.test_intro')}</p>
                <dl class="checks">
                    <div>
                        <dt>${this.t('example.ask_delivery')}</dt>
                        <dd class="note">${this.t('example.check_' + schedule)}</dd>
                    </div>
                    <div>
                        <dt>${this.t('example.ask_address')}</dt>
                        <dd class="note">${this.t('example.check_handoff')}</dd>
                    </div>
                </dl>
                <p class="note">${this.t('example.retry')}</p>
            </details>
            <div class="guide">
                <a href=${docs + 'scenarios/flows/create-first-agent/'}>${this.t('example.guide')}</a>
                <a href=${docs + 'scenarios/flows/test-agent-in-chat/'}>${this.t('example.chat_guide')}</a>
                <a href=${docs + 'start-here/#worktracker-operators'}>${this.t('example.handoff_guide')}</a>
            </div>
        `;
    }
}

customElements.define('landing-example', LandingExample);
