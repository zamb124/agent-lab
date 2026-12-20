import { css, html } from 'lit';
import '@platform/lib/components/fields/platform-field.js';
import { isPlainObject } from '../../_helpers/flows-resolvers.js';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { codeValidationStyles, renderCodeValidation, type CodeValidationState } from '@platform/lib/components/code-validation-status.js';
import './flows-code-language-segment.js';
import '../editors/flows-code-editor.js';

/** Один запрос на актуальный текст. Смена языка отменяет прежний результат
 * сразу, до запуска следующей проверки по таймеру. */
export class CodeValidation {
    private readonly op;
    private readonly host: PlatformElement;
    private generation = 0;
    private timer = 0;
    status: CodeValidationState = 'idle';
    message = '';

    constructor(host: PlatformElement) {
        this.host = host;
        this.op = host.useOp('flows/code_validate');
        host.addController(this);
    }

    hostDisconnected() {
        this.reset();
    }

    reset() {
        this.generation++;
        window.clearTimeout(this.timer);
        this.timer = 0;
        this.status = 'idle';
        this.message = '';
    }

    schedule(payload: Record<string, unknown> | null) {
        this.reset();
        if (!payload) return;
        this.status = 'pending';
        this.timer = window.setTimeout(() => {
            this.timer = 0;
            void this.run(payload);
        }, 650);
    }

    async run(payload: Record<string, unknown>) {
        const generation = ++this.generation;
        this.status = 'pending';
        this.message = '';
        this.host.requestUpdate();
        try {
            const result = await this.op.run(payload);
            if (generation !== this.generation) return;
            if (isPlainObject(result) && result.valid === true) {
                this.status = 'valid';
            } else {
                this.status = 'invalid';
                this.message = isPlainObject(result) && result.stage === 'billing'
                    ? this.host.t('code_agent_editor.balance_blocked')
                    : isPlainObject(result) && typeof result.error === 'string' && result.error
                        ? result.error
                        : this.op.error || this.host.t('code_workbench.validation_invalid');
            }
        } catch (error) {
            if (generation !== this.generation) return;
            this.status = 'invalid';
            this.message = error instanceof Error ? error.message : String(error);
        }
        this.host.requestUpdate();
    }
}

export function entrypointField(host: PlatformElement, value: string, update: (name: string) => void) {
    return html`
        <platform-field
            class="entrypoint"
            mode="edit"
            type="string"
            .label=${host.t('code_workbench.entrypoint')}
            .value=${value}
            @change=${(event: CustomEvent<{ value: string | null }>) => {
                event.stopPropagation();
                update(event.detail.value?.trim() || '');
            }}
        ></platform-field>
    `;
}

export function validationStatus(host: PlatformElement, state: CodeValidationState, message: string) {
    const label = state === 'invalid' && message ? message
        : state === 'idle' ? ''
        : host.t(`code_workbench.validation_${state === 'pending' ? 'checking' : state}`);
    return renderCodeValidation(state, label);
}

/** Действия редактора и выбор языка используют одну панель даже в полноэкранном режиме. */
export function codeField(host: PlatformElement, field: {
    label: string;
    language: string;
    code: string;
    status: CodeValidationState;
    message: string;
    setLanguage: (value: string) => void;
    setCode: (value: string) => void;
}) {
    return html`
        <div class="code-field-caption">
            <span>${field.label}</span>
            ${validationStatus(host, field.status, field.message)}
        </div>
        <flows-code-editor
            line-wrapping
            .language=${field.language}
            .value=${field.code}
            aria-label=${field.label}
            @change=${(event: CustomEvent<{ value: string }>) => field.setCode(event.detail.value)}
        >
            <flows-code-language-segment
                slot="toolbar-start"
                density="default"
                .value=${field.language}
                aria-label=${host.t('code_workbench.language_aria')}
                @change=${(event: CustomEvent<{ value: string }>) => {
                    event.stopPropagation();
                    field.setLanguage(event.detail.value);
                }}
            ></flows-code-language-segment>
        </flows-code-editor>
    `;
}

export const codeFieldStyles = css`
    ${codeValidationStyles}
    .code-field-caption {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--space-2);
        flex-wrap: wrap;
        font-size: var(--field-pill-label-size);
        font-weight: var(--field-pill-label-weight);
        line-height: var(--field-pill-label-line);
    }
    .code-field-caption .code-validation-status:not([data-state='invalid']) {
        background: transparent;
        border: none;
        padding: 0;
        height: auto;
        max-width: 100%;
    }
    .code-field-caption .code-validation-status[data-state='invalid'] {
        flex-basis: 100%;
        max-width: 100%;
        border-radius: var(--radius-md);
    }
`;
