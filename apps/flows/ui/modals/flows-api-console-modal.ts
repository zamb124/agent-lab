/**
 * flows-api-console-modal — A2A спецификация и live-run для текущего flow.
 */

import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import {
    a2aEndpointUrl, a2aRequestHeaders, buildGetTaskBody, buildSendMessageBody,
    buildUserMessage, normalizeFlowUIBranchId,
} from '@platform/lib/a2a/a2a-codec.js';
import { A2A_PROTOCOL_VERSION, INTERRUPTED_TASK_STATES, TERMINAL_TASK_STATES } from '@platform/lib/a2a/constants.js';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { MOBILE_MAX_WIDTH_PX, MOBILE_SHELL_MQ } from '@platform/lib/utils/viewport-breakpoints.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { buildScenarioDocumentationUrl } from '@platform/lib/utils/documentation-url.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/fields/platform-field.js';
import '../components/editors/flows-code-editor.js';
import { asObject, isPlainObject } from '../_helpers/flows-resolvers.js';
import { formatJsonPretty } from '@platform/lib/utils/json-format.js';
import { panelShellStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';

import { listSystemVariableKeys } from '@platform/lib/components/variables/platform-system-variables-catalog.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

const TAB_KEYS = Object.freeze(['start', 'examples', 'fields', 'run']);
const LANG_KEYS = Object.freeze(['curl', 'python', 'javascript']);
const MODE_KEYS = Object.freeze(['stream', 'sync', 'async']);
const SYSTEM_VARIABLE_KEYS = Object.freeze(listSystemVariableKeys());

function labelRow(name: string, key: string): [string, string] {
    return [name, key];
}

const METHOD_ROWS = Object.freeze([
    labelRow('SendStreamingMessage', 'api_console.method_stream'),
    labelRow('SendMessage', 'api_console.method_send'),
    labelRow('GetTask', 'api_console.method_get'),
    labelRow('CancelTask', 'api_console.method_cancel'),
    labelRow('SubscribeToTask', 'api_console.method_subscribe_to_task'),
    labelRow('GetExtendedAgentCard', 'api_console.method_card'),
    labelRow('*TaskPushNotificationConfig', 'api_console.method_push'),
]);
const JSON_RPC_FIELD_ROWS = Object.freeze([
    labelRow('jsonrpc', 'api_console.field_jsonrpc'),
    labelRow('id', 'api_console.field_id'),
    labelRow('method', 'api_console.field_method'),
    labelRow('params', 'api_console.field_params'),
    labelRow('params.message', 'api_console.field_params_message'),
    labelRow('params.message.messageId', 'api_console.field_message_id'),
    labelRow('params.message.role', 'api_console.field_role'),
    labelRow('params.message.parts', 'api_console.field_parts'),
    labelRow('params.message.contextId', 'api_console.field_context_id'),
    labelRow('params.message.taskId', 'api_console.field_task_id'),
    labelRow('params.metadata', 'api_console.field_metadata'),
    labelRow('params.metadata.branch', 'api_console.field_branch'),
    labelRow('params.metadata.variables', 'api_console.field_variables'),
    labelRow('params.metadata.version', 'api_console.field_version'),
    labelRow('params.metadata.breakpoints', 'api_console.field_breakpoints'),
    labelRow('params.metadata.triggers', 'api_console.field_triggers'),
    labelRow('params.configuration.returnImmediately', 'api_console.field_return_immediately'),
]);
const VARIABLE_FIELD_ROWS = Object.freeze([
    labelRow('value', 'api_console.var_field_value'),
    labelRow('secret', 'api_console.var_field_secret'),
    labelRow('public', 'api_console.var_field_public'),
    labelRow('title', 'api_console.var_field_title'),
    labelRow('description', 'api_console.var_field_description'),
    labelRow('order', 'api_console.var_field_order'),
]);

function isListed(values: readonly string[], value: unknown): value is string {
    if (typeof value !== 'string') return false;
    for (const item of values) {
        if (item === value) return true;
    }
    return false;
}

function exampleForLanguage(examples: { curl: string; python: string; javascript: string }, language: string): string {
    if (language === 'curl' || language === 'python' || language === 'javascript') {
        return examples[language];
    }
    throw new Error(`flows-api-console-modal: unknown language ${language}`);
}

function _safeToken(value: unknown) {
    const raw = typeof value === 'string' && value.trim() !== '' ? value.trim() : 'flow';
    return raw.replace(/[^a-zA-Z0-9_:-]/g, '_');
}

function _sampleContextId(flowId: string, branchId: string) {
    return `api_${_safeToken(flowId)}_${_safeToken(normalizeFlowUIBranchId(branchId))}_demo`;
}

function _normalizeVariable(raw: unknown) {
    if (raw === null) {
        return { value: '', secret: false, public: false, title: '', description: '', order: null };
    }
    if (raw === undefined) {
        return { value: '', secret: false, public: false, title: '', description: '', order: null };
    }
    if (isPlainObject(raw) && 'value' in raw) {
        return {
            value: raw.value,
            secret: Boolean(raw.secret),
            public: Boolean(raw.public),
            title: typeof raw.title === 'string' ? raw.title : '',
            description: typeof raw.description === 'string' ? raw.description : '',
            order: typeof raw.order === 'number' ? raw.order : null,
        };
    }
    return { value: raw, secret: false, public: false, title: '', description: '', order: null };
}

function _visibleVariableValue(raw: unknown) {
    const v = _normalizeVariable(raw);
    if (v.secret) {
        return '***';
    }
    if (typeof v.value === 'string') {
        return v.value;
    }
    return JSON.stringify(v.value);
}

function _publicVariableEntries(variables: unknown) {
    const obj = isPlainObject(variables) ? variables : {};
    return Object.entries(obj)
        .map(([key, raw]) => ({ key, ..._normalizeVariable(raw) }))
        .sort((a, b) => {
            const ao = typeof a.order === 'number' ? a.order : 100000;
            const bo = typeof b.order === 'number' ? b.order : 100000;
            if (ao !== bo) {
                return ao - bo;
            }
            return a.key.localeCompare(b.key);
        });
}

function _displayJson(value: unknown) {
    if (typeof value === 'string') {
        return value;
    }
    return formatJsonPretty(value);
}

function _shellSingleQuote(value: unknown) {
    return `'${String(value).replace(/'/g, `'\\''`)}'`;
}

function _readVariablesText(text: unknown): { variables: Record<string, unknown> } | { error: string } {
    const raw = typeof text === 'string' ? text.trim() : '';
    if (raw.length === 0) {
        return { variables: {} };
    }
    let parsed: unknown;
    try {
        parsed = JSON.parse(raw);
    } catch (err) {
        if (!(err instanceof SyntaxError)) throw err;
        return { error: err.message };
    }
    if (!isPlainObject(parsed)) {
        return { error: 'metadata.variables must be a JSON object' };
    }
    return { variables: parsed };
}

function _parseVariablesText(text: unknown) {
    const read = _readVariablesText(text);
    if ('error' in read) {
        throw new Error(read.error);
    }
    return read.variables;
}

function _methodForMode(mode: string) {
    if (mode === 'stream') {
        return 'SendStreamingMessage';
    }
    return 'SendMessage';
}

function _acceptForMode(mode: string) {
    if (mode === 'stream') {
        return 'text/event-stream';
    }
    return 'application/json';
}

function _resultResponse(result: unknown) {
    return isPlainObject(result) && isPlainObject(result.response) ? result.response : null;
}

function _resultRequest(result: unknown) {
    return isPlainObject(result) && isPlainObject(result.request) ? result.request : null;
}

function _resultStreamEvents(result: unknown) {
    if (isPlainObject(result) && Array.isArray(result.stream_events)) {
        return result.stream_events;
    }
    if (isPlainObject(result) && Array.isArray(result.frames)) {
        return result.frames.map((frame: unknown, index: number) => ({ index, event: 'message', data: frame }));
    }
    return [];
}

function _resultPollExchanges(result: unknown) {
    if (isPlainObject(result) && Array.isArray(result.poll_exchanges)) {
        return result.poll_exchanges;
    }
    return [];
}

function _responseBodyForResult(result: unknown) {
    const response = _resultResponse(result);
    if (response && 'body' in response) {
        return response.body;
    }
    if (isPlainObject(result) && 'raw' in result) {
        return result.raw;
    }
    return result;
}

function _rawResponseTextForResult(result: unknown) {
    const response = _resultResponse(result);
    if (response && typeof response.raw_text === 'string' && response.raw_text.length > 0) {
        return response.raw_text;
    }
    return _displayJson(_responseBodyForResult(result));
}

function _resultHeadersPayload(result: unknown) {
    return {
        request: _resultRequest(result),
        response: _resultResponse(result),
    };
}

function _resultViewPayload(result: unknown, view: unknown) {
    if (view === 'events') {
        return _resultStreamEvents(result);
    }
    if (view === 'headers') {
        return _resultHeadersPayload(result);
    }
    if (view === 'raw') {
        return _rawResponseTextForResult(result);
    }
    if (view === 'polls') {
        return _resultPollExchanges(result);
    }
    if (view === 'full') {
        return result;
    }
    return _responseBodyForResult(result);
}

export class FlowsApiConsoleModal extends PlatformModal {
    static modalKind = 'flows.api_console';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        flowId: { type: String, attribute: 'flow-id' },
        branchId: { type: String, attribute: 'branch-id' },
        _activeTab: { state: true },
        _language: { state: true },
        _mode: { state: true },
        _messageText: { state: true },
        _contextId: { state: true },
        _variablesText: { state: true },
        _result: { state: true },
        _resultView: { state: true },
        _lastError: { state: true },
    }
    declare flowId: string;
    declare branchId: string;
    declare _activeTab: string;
    declare _language: string;
    declare _mode: string;
    declare _messageText: string;
    declare _contextId: string;
    declare _variablesText: string;
    declare _result: unknown;
    declare _resultView: string;
    declare _lastError: string;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        panelShellStyles,
        css`
            :host {
                --modal-width: min(1360px, calc(100vw - 24px));
            }
            .header-btn.docs-link {
                width: auto;
                min-width: 28px;
                padding: 0 var(--space-2);
                gap: var(--space-1);
                border-radius: var(--radius-full);
                text-decoration: none;
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                box-sizing: border-box;
            }
            .modal.full .modal-content:has(.api-console-shell) {
                display: flex;
                flex-direction: column;
                min-height: 0;
                overflow: hidden;
            }
            .api-console-shell {
                min-height: 0;
                flex: 1 1 auto;
                display: grid;
                grid-template-columns: 220px minmax(0, 1fr) minmax(330px, 0.42fr);
                gap: var(--space-3);
                overflow: hidden;
            }
            .api-console-shell.run-focused {
                grid-template-columns: 220px minmax(0, 1fr);
            }
            .api-side,
            .api-main,
            .api-live {
                min-height: 0;
                overflow: auto;
                border: 1px solid var(--border-subtle);
                background: var(--glass-solid-subtle);
                border-radius: var(--radius-md);
            }
            .api-side {
                padding: var(--space-3);
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .api-main,
            .api-live {
                padding: var(--space-4);
            }
            .api-nav {
                display: block;
            }
            .mode-tabs,
            .lang-tabs,
            .response-tabs {
                min-width: 0;
            }
            .endpoint-card {
                display: grid;
                gap: var(--space-2);
                padding: var(--space-3);
                border-radius: var(--radius-md);
                background: var(--glass-solid-medium);
                border: 1px solid var(--border-subtle);
            }
            .endpoint-label {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0;
            }
            .endpoint-value {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-primary);
                overflow-wrap: anywhere;
            }
            .hero {
                display: grid;
                gap: var(--space-3);
                padding-bottom: var(--space-4);
                border-bottom: 1px solid var(--border-subtle);
                margin-bottom: var(--space-4);
            }
            .hero-title {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                margin: 0;
                font-size: var(--text-xl);
                color: var(--text-primary);
            }
            .hero-sub {
                margin: 0;
                color: var(--text-secondary);
                line-height: 1.5;
                max-width: 920px;
            }
            .metric-grid {
                display: grid;
                grid-template-columns: repeat(4, minmax(0, 1fr));
                gap: var(--space-2);
            }
            .metric {
                padding: var(--space-2);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-sm);
                background: var(--glass-solid-medium);
                min-width: 0;
            }
            .metric span {
                display: block;
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                margin-bottom: 3px;
            }
            .metric code {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-primary);
                overflow-wrap: anywhere;
            }
            .section {
                display: grid;
                gap: var(--space-3);
                margin-bottom: var(--space-5);
            }
            .section-title {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                margin: 0;
                color: var(--text-primary);
                font-size: var(--text-base);
                font-weight: var(--font-semibold);
            }
            .section-copy {
                margin: 0;
                color: var(--text-secondary);
                line-height: 1.55;
                font-size: var(--text-sm);
            }
            .steps {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-2);
            }
            .step {
                border: 1px solid var(--border-subtle);
                background: var(--glass-solid-medium);
                border-radius: var(--radius-md);
                padding: var(--space-3);
                display: grid;
                gap: var(--space-2);
            }
            .step b {
                color: var(--text-primary);
                font-size: var(--text-sm);
            }
            .step p {
                margin: 0;
                color: var(--text-secondary);
                line-height: 1.45;
                font-size: var(--text-sm);
            }
            .code-head,
            .run-head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                margin-bottom: var(--space-2);
            }
            .lang-tabs {
                flex-shrink: 0;
            }
            .mode-docs {
                display: grid;
                gap: var(--space-2);
                margin-top: var(--space-3);
            }
            .mode-doc[hidden] {
                display: none;
            }
            .mode-doc code {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--accent);
            }
            .mode-doc p {
                margin: var(--space-2) 0 0;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                line-height: 1.45;
            }
            pre {
                margin: 0;
                padding: var(--space-3);
                border-radius: var(--radius-md);
                background: var(--bg-elevated);
                border: 1px solid var(--border-subtle);
                color: var(--text-primary);
                overflow: auto;
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                line-height: 1.55;
                max-height: 420px;
            }
            .table-wrap {
                container: api-table / inline-size;
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                overflow: hidden;
                background: var(--glass-solid-medium);
            }
            table {
                width: 100%;
                border-collapse: collapse;
                table-layout: fixed;
            }
            th,
            td {
                overflow-wrap: anywhere;
                padding: var(--space-2);
                border-bottom: 1px solid var(--border-subtle);
                text-align: left;
                vertical-align: top;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                line-height: 1.45;
            }
            tr:last-child td {
                border-bottom: none;
            }
            th {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                text-transform: uppercase;
                letter-spacing: 0;
                font-weight: var(--font-medium);
            }
            td code,
            th code {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-primary);
            }
            @container api-table (max-width: 26rem) {
                thead { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
                table, tbody, tr, td { display: block; }
                tr { padding: var(--space-3); }
                tr + tr { border-top: 1px solid var(--border-subtle); }
                td { border: 0; padding: 0; }
                td + td { margin-top: var(--space-2); }
                td::before {
                    display: block;
                    content: attr(data-label);
                    color: var(--text-tertiary);
                    font-size: var(--text-xs);
                    font-weight: var(--font-semibold);
                }
            }
            .pill-row {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-1);
            }
            .pill {
                display: inline-flex;
                align-items: center;
                min-height: 22px;
                padding: 0 var(--space-2);
                border-radius: var(--radius-full);
                border: 1px solid var(--border-subtle);
                background: var(--glass-solid-subtle);
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-family: var(--font-mono);
            }
            .pill[data-tone="accent"] {
                color: var(--accent);
                border-color: var(--accent);
            }
            .run-form {
                display: grid;
                gap: var(--space-3);
            }
            .run-field-label {
                display: block;
                margin-bottom: var(--space-1);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                text-transform: uppercase;
                letter-spacing: 0;
            }
            .run-actions {
                display: flex;
                gap: var(--space-2);
                align-items: center;
                justify-content: flex-end;
            }
            .run-workbench {
                display: grid;
                grid-template-columns: minmax(340px, 0.42fr) minmax(0, 1fr);
                gap: var(--space-3);
                align-items: start;
            }
            .run-column {
                min-width: 0;
                display: grid;
                gap: var(--space-3);
            }
            .content-panel {
                border-radius: var(--radius-md);
            }
            .content-panel-head {
                min-height: 46px;
                padding: var(--space-2) var(--space-3);
                background: var(--glass-solid-medium);
            }
            .content-panel-title {
                min-width: 0;
                display: flex;
                align-items: center;
                gap: var(--space-2);
                color: var(--text-primary);
                font-weight: var(--font-semibold);
                font-size: var(--text-sm);
            }
            .content-panel-title span {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .content-panel-body.run-form,
            .content-panel-body {
                min-width: 0;
                display: grid;
                gap: var(--space-3);
                padding: var(--space-3);
            }
            .request-header-grid {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-2);
            }
            .request-header {
                min-width: 0;
                padding: var(--space-2);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-sm);
                background: var(--glass-solid-medium);
            }
            .request-header span {
                display: block;
                margin-bottom: 3px;
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }
            .request-header code {
                display: block;
                color: var(--text-primary);
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                overflow-wrap: anywhere;
            }
            .api-json-editor {
                height: 260px;
                min-height: 240px;
                background: var(--bg-elevated);
            }
            .api-json-editor.compact {
                height: 180px;
                min-height: 180px;
            }
            .api-json-editor.tall {
                height: min(520px, 52vh);
                min-height: 420px;
            }
            .api-code-editor {
                height: 420px;
                min-height: 360px;
                background: var(--bg-elevated);
            }
            .api-code-editor.short {
                height: 220px;
                min-height: 220px;
            }
            .response-inspector {
                min-width: 0;
                display: grid;
                gap: var(--space-3);
            }
            .status-strip {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
                gap: var(--space-2);
            }
            .status-item {
                min-width: 0;
                padding: var(--space-2);
                border-radius: var(--radius-sm);
                border: 1px solid var(--border-subtle);
                background: var(--glass-solid-medium);
            }
            .status-item b {
                display: block;
                margin-bottom: 2px;
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
            }
            .status-item code,
            .status-item span {
                display: block;
                color: var(--text-primary);
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                overflow-wrap: anywhere;
            }
            .status-item[data-tone="ok"] {
                border-color: var(--success-border);
                background: var(--success-bg);
            }
            .status-item[data-tone="error"] {
                border-color: var(--error-border);
                background: var(--error-bg);
            }
            .assistant-response {
                min-height: 72px;
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                background: var(--bg-elevated);
                color: var(--text-primary);
                padding: var(--space-3);
                line-height: 1.55;
                white-space: pre-wrap;
                overflow-wrap: anywhere;
            }
            .response-tabs {
                margin-bottom: var(--space-2);
            }
            .run-result {
                display: grid;
                gap: var(--space-2);
                margin-top: var(--space-4);
            }
            .result-box {
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                background: var(--bg-elevated);
                padding: var(--space-3);
                color: var(--text-secondary);
                line-height: 1.55;
                white-space: pre-wrap;
                overflow-wrap: anywhere;
                min-height: 92px;
                max-height: 220px;
                overflow: auto;
                font-size: var(--text-sm);
            }
            .error-box {
                border-color: var(--error-border);
                background: var(--error-bg);
                color: var(--error);
            }
            .empty-note {
                padding: var(--space-3);
                border: 1px dashed var(--border-subtle);
                border-radius: var(--radius-md);
                color: var(--text-tertiary);
                font-size: var(--text-sm);
                line-height: 1.45;
            }
            @media (max-width: 1120px) {
                .api-console-shell,
                .api-console-shell.run-focused {
                    grid-template-columns: 190px minmax(0, 1fr);
                }
                .api-live {
                    grid-column: 1 / -1;
                }
            }
            @media (max-width: ${MOBILE_MAX_WIDTH_PX}px) {
                .api-side {
                    gap: var(--space-2);
                    padding: 0;
                    background: transparent;
                    border: 0;
                }
                .api-side summary {
                    padding-inline: var(--space-3);
                    line-height: var(--control-height);
                    cursor: pointer;
                    font-size: var(--text-sm);
                    color: var(--text-secondary);
                }
                .header-btn.docs-link {
                    width: var(--platform-bottom-nav-tap-target);
                    padding: 0;
                }
                .header-btn.docs-link span {
                    display: none;
                }
                .api-console-shell,
                .api-console-shell.run-focused {
                    grid-template-columns: minmax(0, 1fr);
                    grid-auto-rows: max-content;
                    align-content: start;
                    overflow: auto;
                }
                .metric-grid,
                .steps {
                    grid-template-columns: minmax(0, 1fr);
                }
                .api-side,
                .api-main,
                .api-live {
                    min-width: 0;
                    overflow: visible;
                }
                .run-workbench,
                .request-header-grid,
                .status-strip {
                    grid-template-columns: minmax(0, 1fr);
                }
            }
        `,
    ];
    private readonly _mobile = window.matchMedia(MOBILE_SHELL_MQ);

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(this._mobile, 'change', () => this.requestUpdate());
    }

    private _editor: ControllerFor<'flows/editor'>;
    private _run: OpController;
    private _localeSelect: SelectController<string>;

    constructor() {
        super();
        this.size = 'full';
        this.flowId = '';
        this.branchId = 'base';
        this._activeTab = 'start';
        this._language = 'curl';
        this._mode = 'stream';
        this._messageText = '';
        this._contextId = '';
        this._variablesText = '{}';
        this._result = null;
        this._resultView = 'response';
        this._lastError = '';
        this._editor = this.useOp('flows/editor');
        this._run = this.useOp('flows/api_console_run');
        this._localeSelect = this.select((state) => state.i18n.locale);
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('open') && this.open) {
            this._ensureDefaults();
        }
        let identityChanged = changed.has('flowId');
        if (!identityChanged) {
            identityChanged = changed.has('branchId');
        }
        if (identityChanged) {
            this._ensureDefaults();
        }
    }

    _ensureDefaults() {
        if (typeof this._messageText !== 'string') {
            this._messageText = this.t('api_console.default_message');
        }
        if ((this._messageText.length) === 0) {
            this._messageText = this.t('api_console.default_message');
        }
        if (typeof this._contextId !== 'string') {
            this._contextId = _sampleContextId(this.flowId, this.branchId);
        }
        if ((this._contextId.length) === 0) {
            this._contextId = _sampleContextId(this.flowId, this.branchId);
        }
        if (typeof this._variablesText !== 'string') {
            this._variablesText = '{}';
        }
        if ((this._variablesText.trim()).length === 0) {
            this._variablesText = '{}';
        }
    }

    _setTab(tab: unknown) {
        if (!isListed(TAB_KEYS, tab)) {
            throw new Error(`flows-api-console-modal: unknown tab ${String(tab)}`);
        }
        this._activeTab = tab;
    }

    _setLanguage(language: string) {
        if (!LANG_KEYS.includes(language)) {
            throw new Error(`flows-api-console-modal: unknown language ${language}`);
        }
        this._language = language;
    }

    _setMode(mode: string) {
        if (!MODE_KEYS.includes(mode)) {
            throw new Error(`flows-api-console-modal: unknown mode ${mode}`);
        }
        this._mode = mode;
        this._result = null;
        this._resultView = 'response';
        this._lastError = '';
    }

    _setResultView(view: unknown) {
        const tabs = this._resultTabs(isPlainObject(this._result) ? this._result : null);
        if (!isListed(tabs, view)) {
            throw new Error(`flows-api-console-modal: unknown result view ${String(view)}`);
        }
        this._resultView = view;
    }

    _flowState() {
        return asObject(this._editor.state);
    }

    _flowConfig() {
        const state = this._flowState();
        return isPlainObject((state).flowConfig) ? (state).flowConfig : {};
    }

    _branchData() {
        const state = this._flowState();
        return isPlainObject((state).branchData) ? (state).branchData : {};
    }

    _variablesEntries() {
        const branchData = this._branchData();
        return _publicVariableEntries(branchData.variables);
    }

    _endpointPath() {
        const id = typeof this.flowId === 'string' && this.flowId.length > 0 ? this.flowId : ':flow_id';
        return a2aEndpointUrl({ baseUrl: '/flows', flowId: id });
    }

    _endpointUrl() {
        const origin =
            typeof window !== 'undefined' && window.location && typeof window.location.origin === 'string'
                ? window.location.origin
                : 'https://your-company.example.com';
        return `${origin}${this._endpointPath()}`;
    }

    _documentationUrl() {
        return buildScenarioDocumentationUrl({
            service: 'flows',
            slug: 'api-console',
            locale: this._localeSelect.value,
        });
    }

    _requestBody(mode = this._mode, sample = false) {
        const message = buildUserMessage({ text: this._messageText, contextId: this._contextId });
        if (sample) message.messageId = 'msg_001';
        const request = buildSendMessageBody(message, {
            streaming: mode === 'stream',
            returnImmediately: mode === 'async',
            branchId: this.branchId,
            variables: _parseVariablesText(this._variablesText),
        });
        if (sample) request.id = 'req_001';
        return request;
    }

    _sampleBody(mode = this._mode) {
        return this._requestBody(mode, true);
    }

    _examples() {
        const mode = this._mode;
        const body = this._sampleBody(mode);
        const bodyText = formatJsonPretty(body);
        const endpoint = this._endpointUrl();
        const flowId = typeof this.flowId === 'string' && this.flowId.length > 0 ? this.flowId : 'your_flow_id';
        const baseUrl = endpoint.replace(this._endpointPath(), '');
        const accept = _acceptForMode(mode);
        const getTaskBodyText = formatJsonPretty({ ...buildGetTaskBody('TASK_ID', 20), id: 'get_001' });
        const settled = JSON.stringify([...TERMINAL_TASK_STATES, ...INTERRUPTED_TASK_STATES]);
        const asyncCurlSuffix = mode === 'async'
            ? `)
TASK_ID=$(printf '%s' "$SUBMITTED" | jq -er '.result.task.id') || exit 1
POLL=$(printf '%s' ${_shellSingleQuote(getTaskBodyText)} | jq --arg id "$TASK_ID" '.params.id = $id')
curl "$BASE_URL/flows/api/v1/${flowId}" \\
  -H "Authorization: Bearer $TOKEN" \\
  -H "A2A-Version: ${A2A_PROTOCOL_VERSION}" \\
  -H "Accept: application/json" \\
  -H "Content-Type: application/json" \\
  --data-raw "$POLL"`
            : '';
        const syncPythonTail = mode === 'stream'
            ? `with requests.post(
    f"{base_url}/flows/api/v1/${flowId}",
    headers={
        "Authorization": f"Bearer {token}",
        "A2A-Version": "${A2A_PROTOCOL_VERSION}",
        "Accept": "text/event-stream",
        "Content-Type": "application/json",
    },
    json=payload,
    stream=True,
    timeout=300,
) as response:
    response.raise_for_status()
    for line in response.iter_lines(decode_unicode=True):
        if not line or not line.startswith("data: "):
            continue
        frame = json.loads(line[6:])
        if "error" in frame:
            raise RuntimeError(frame["error"])
        print(json.dumps(frame["result"], ensure_ascii=False, indent=2))`
            : `response = requests.post(
    f"{base_url}/flows/api/v1/${flowId}",
    headers={
        "Authorization": f"Bearer {token}",
        "A2A-Version": "${A2A_PROTOCOL_VERSION}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    },
    json=payload,
    timeout=300,
)
response.raise_for_status()
frame = response.json()
if "error" in frame:
    raise RuntimeError(frame["error"])
print(json.dumps(frame["result"], ensure_ascii=False, indent=2))`;
        const asyncPythonSuffix = mode === 'async'
            ? `

poll_payload = ${getTaskBodyText}
poll_payload["params"]["id"] = frame["result"]["task"]["id"]
for _ in range(60):
    poll = requests.post(
        f"{base_url}/flows/api/v1/${flowId}",
        headers={
            "Authorization": f"Bearer {token}",
            "A2A-Version": "${A2A_PROTOCOL_VERSION}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        json=poll_payload,
        timeout=30,
    )
    poll.raise_for_status()
    poll_frame = poll.json()
    if "error" in poll_frame:
        raise RuntimeError(poll_frame["error"])
    task = poll_frame["result"]
    state = task["status"]["state"]
    if state in ${settled}:
        print(json.dumps(task, ensure_ascii=False, indent=2))
        break
    time.sleep(1)`
            : '';
        const jsRequest = mode === 'stream'
            ? `const response = await globalThis["fetch"](\`\${baseUrl}/flows/api/v1/${flowId}\`, {
  method: "POST",
  headers: {
    Authorization: \`Bearer \${token}\`,
    "A2A-Version": "${A2A_PROTOCOL_VERSION}",
    Accept: "text/event-stream",
    "Content-Type": "application/json",
  },
  body: JSON.stringify(payload),
});

if (!response.ok) {
  throw new Error(await response.text());
}

const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
let buffer = "";
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buffer += value;
  const lines = buffer.split("\\n");
  buffer = lines.pop();
  for (const line of lines) {
    if (!line.startsWith("data: ")) continue;
    const frame = JSON.parse(line.slice(6));
    if (frame.error) throw new Error(JSON.stringify(frame.error));
    console.log(frame.result);
  }
}`
            : `const response = await globalThis["fetch"](\`\${baseUrl}/flows/api/v1/${flowId}\`, {
  method: "POST",
  headers: {
    Authorization: \`Bearer \${token}\`,
    "A2A-Version": "${A2A_PROTOCOL_VERSION}",
    Accept: "application/json",
    "Content-Type": "application/json",
  },
  body: JSON.stringify(payload),
});

if (!response.ok) {
  throw new Error(await response.text());
}

const frame = await response.json();
if (frame.error) throw new Error(JSON.stringify(frame.error));
console.log(frame.result);`;
        const asyncJsSuffix = mode === 'async'
            ? `

const pollPayload = ${getTaskBodyText};
pollPayload.params.id = frame.result.task.id;
for (let i = 0; i < 60; i += 1) {
  const poll = await globalThis["fetch"](\`\${baseUrl}/flows/api/v1/${flowId}\`, {
    method: "POST",
    headers: {
      Authorization: \`Bearer \${token}\`,
      "A2A-Version": "${A2A_PROTOCOL_VERSION}",
      Accept: "application/json",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(pollPayload),
  });
  if (!poll.ok) throw new Error(await poll.text());
  const pollFrame = await poll.json();
  if (pollFrame.error) throw new Error(JSON.stringify(pollFrame.error));
  const task = pollFrame.result;
  if (${settled}.includes(task.status.state)) {
    console.log(task);
    break;
  }
  await new Promise((resolve) => setTimeout(resolve, 1000));
}`
            : '';
        return {
            curl:
`BASE_URL=${_shellSingleQuote(baseUrl)}
TOKEN="<your_api_token>"

${mode === 'async' ? 'SUBMITTED=$(' : ''}curl ${mode === 'stream' ? '-N ' : ''}"$BASE_URL/flows/api/v1/${flowId}" \\
  -H "Authorization: Bearer $TOKEN" \\
  -H "A2A-Version: ${A2A_PROTOCOL_VERSION}" \\
  -H "Accept: ${accept}" \\
  -H "Content-Type: application/json" \\
  --data-raw ${_shellSingleQuote(bodyText)}${asyncCurlSuffix}`,
            python:
`import json
import time
import requests

base_url = "${baseUrl}"
token = "<your_api_token>"
payload = json.loads(${JSON.stringify(bodyText)})

${syncPythonTail}${asyncPythonSuffix}`,
            javascript:
`const baseUrl = "${baseUrl}";
const token = "<your_api_token>";
const payload = ${bodyText};

${jsRequest}${asyncJsSuffix}`,
        };
    }

    _currentExample() {
        return exampleForLanguage(this._examples(), this._language);
    }

    _currentExampleLanguage() {
        if (this._language === 'python') {
            return 'python';
        }
        if (this._language === 'javascript') {
            return 'javascript';
        }
        return 'text';
    }

    async _copy(text: unknown) {
        if (typeof text !== 'string') {
            throw new Error('flows-api-console-modal: copy text required');
        }
        if (text.length === 0) {
            throw new Error('flows-api-console-modal: copy text required');
        }
        await this.copyToClipboard(text, {
            success_i18n_key: 'flows:api_console.copy_success',
            error_i18n_key: 'flows:api_console.copy_error',
        });
    }

    async _runRequest() {
        if (typeof this.flowId !== 'string') {
            throw new Error('flows-api-console-modal: flowId required');
        }
        if (this.flowId.length === 0) {
            throw new Error('flows-api-console-modal: flowId required');
        }
        this._lastError = '';
        this._result = null;
        let body;
        try {
            body = this._requestBody();
        } catch (err) {
            this._lastError = err instanceof Error ? err.message : String(err);
            return;
        }
        try {
            const result = await this._run.run({ flow_id: this.flowId, body });
            this._result = result;
            this._resultView = 'response';
        } catch (err) {
            this._lastError = err instanceof Error ? err.message : String(err);
        }
    }

    _resetContext() {
        this._contextId = _sampleContextId(this.flowId, this.branchId);
        this._result = null;
        this._resultView = 'response';
        this._lastError = '';
    }

    override renderHeader() {
        return html`${this.t('api_console.title')}`;
    }

    override renderHeaderActions() {
        return html`
            <a
                class="header-btn docs-link"
                href=${this._documentationUrl()}
                target="_blank"
                rel="noopener noreferrer"
                title=${this.t('api_console.instruction_title')}
                aria-label=${this.t('api_console.instruction_title')}
            >
                <platform-icon name="book-open" size="16"></platform-icon>
                <span>${this.t('api_console.instruction')}</span>
            </a>
            <platform-button icon-only
                variant="ghost"
                density="compact"
                aria-label=${this.t('api_console.copy_body')}
                @click=${() => this._copy(formatJsonPretty(this._sampleBody()))}
            >
                <platform-icon name="copy" size="16"></platform-icon>
            </platform-button>
        `;
    }

    _navIcon(key: string) {
        if (key === 'run') return 'play';
        if (key === 'fields') return 'table';
        if (key === 'examples') return 'code';
        return 'book-open';
    }

    _renderNav() {
        return html`
            <platform-segmented-control
                class="api-nav"
                orientation=${this._mobile.matches ? 'horizontal' : 'vertical'}
                full-width
                density="compact"
                .value=${this._activeTab}
                .items=${TAB_KEYS.map((key) => ({
                    value: key,
                    icon: this._mobile.matches ? '' : this._navIcon(key),
                    label: this.t(`api_console.tab_${key}`),
                    title: this.t(`api_console.tab_${key}`),
                }))}
                aria-label=${this.t('api_console.nav_aria')}
                @change=${(e: CustomEvent) => this._setTab(e.detail.value)}
            ></platform-segmented-control>
        `;
    }

    _renderEndpointCard() {
        return html`
            <div class="endpoint-card">
                <div>
                    <div class="endpoint-label">${this.t('api_console.endpoint')}</div>
                    <div class="endpoint-value">${this._endpointPath()}</div>
                </div>
                <div>
                    <div class="endpoint-label">${this.t('api_console.branch')}</div>
                    <div class="endpoint-value">${normalizeFlowUIBranchId(this.branchId)}</div>
                </div>
                <div>
                    <div class="endpoint-label">${this.t('api_console.protocol')}</div>
                    <div class="endpoint-value">JSON-RPC 2.0 / ${_acceptForMode(this._mode)}</div>
                </div>
                <div>
                    <div class="endpoint-label">${this.t('api_console.mode_label')}</div>
                    <div class="endpoint-value">${this.t(`api_console.mode_${this._mode}`)}</div>
                </div>
            </div>
        `;
    }

    _renderModeSelector() {
        return html`
            <platform-segmented-control
                class="mode-tabs"
                full-width
                density="compact"
                .value=${this._mode}
                .items=${MODE_KEYS.map((mode) => ({
                    value: mode,
                    icon: mode === 'stream' ? 'radio' : mode === 'sync' ? 'send' : 'clock',
                    label: this.t(`api_console.mode_${mode}`),
                    title: this.t(`api_console.mode_${mode}`),
                }))}
                aria-label=${this.t('api_console.mode_tabs_aria')}
                @change=${(e: CustomEvent) => this._setMode(e.detail.value)}
            ></platform-segmented-control>
        `;
    }

    _renderModeCards() {
        return html`
            <platform-segmented-control
                full-width
                density="compact"
                .value=${this._mode}
                .items=${MODE_KEYS.map((mode) => ({
                    value: mode,
                    icon: mode === 'stream' ? 'radio' : mode === 'sync' ? 'send' : 'clock',
                    label: this.t(`api_console.mode_${mode}_title`),
                    title: this.t(`api_console.mode_${mode}_title`),
                }))}
                aria-label=${this.t('api_console.mode_tabs_aria')}
                @change=${(e: CustomEvent) => this._setMode(e.detail.value)}
            ></platform-segmented-control>
            <div class="mode-docs">
                ${MODE_KEYS.map((mode) => html`
                    <div class="mode-doc" ?hidden=${this._mode !== mode}>
                        <code>${_methodForMode(mode)}${mode === 'async' ? ' + returnImmediately' : ''}</code>
                        <p>${this.t(`api_console.mode_${mode}_text`)}</p>
                    </div>
                `)}
            </div>
        `;
    }

    _renderHero() {
        const variables = this._variablesEntries();
        return html`
            <div class="hero">
                <h2 class="hero-title">
                    <platform-icon name="api" size="20"></platform-icon>
                    ${this.t('api_console.hero_title')}
                </h2>
                <p class="hero-sub">${this.t('api_console.hero_subtitle')}</p>
                <div class="metric-grid">
                    <div class="metric">
                        <span>${this.t('api_console.metric_flow')}</span>
                        <code>${this.flowId}</code>
                    </div>
                    <div class="metric">
                        <span>${this.t('api_console.metric_branch')}</span>
                        <code>${normalizeFlowUIBranchId(this.branchId)}</code>
                    </div>
                    <div class="metric">
                        <span>${this.t('api_console.metric_context')}</span>
                        <code>${this._contextId}</code>
                    </div>
                    <div class="metric">
                        <span>${this.t('api_console.metric_variables')}</span>
                        <code>${String(variables.length)}</code>
                    </div>
                </div>
                ${this._renderModeSelector()}
            </div>
        `;
    }

    _renderStart() {
        return html`
            ${this._renderHero()}
            <div class="section">
                <h3 class="section-title"><platform-icon name="list" size="16"></platform-icon>${this.t('api_console.quick_title')}</h3>
                <div class="steps">
                    <div class="step">
                        <b>${this.t('api_console.quick_step_1_title')}</b>
                        <p>${this.t('api_console.quick_step_1_text')}</p>
                    </div>
                    <div class="step">
                        <b>${this.t('api_console.quick_step_2_title')}</b>
                        <p>${this.t('api_console.quick_step_2_text')}</p>
                    </div>
                    <div class="step">
                        <b>${this.t('api_console.quick_step_3_title')}</b>
                        <p>${this.t('api_console.quick_step_3_text')}</p>
                    </div>
                </div>
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="split" size="16"></platform-icon>${this.t('api_console.modes_title')}</h3>
                <p class="section-copy">${this.t('api_console.modes_text')}</p>
                ${this._renderModeCards()}
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="route" size="16"></platform-icon>${this.t('api_console.methods_title')}</h3>
                ${this._renderRowsTable(
                    [this.t('api_console.col_method'), this.t('api_console.col_why')],
                    METHOD_ROWS.map(([name, key]) => [html`<code>${name}</code>`, this.t(key)]),
                )}
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="key" size="16"></platform-icon>${this.t('api_console.auth_title')}</h3>
                <p class="section-copy">${this.t('api_console.auth_text')}</p>
            </div>
        `;
    }

    _renderExamples() {
        const variablesText = _readVariablesText(this._variablesText);
        if ('error' in variablesText) {
            return html`${this._renderHero()}<p class="section-copy">${variablesText.error}</p>`;
        }
        const example = this._currentExample();
        const body = this._sampleBody();
        return html`
            ${this._renderHero()}
            <div class="section">
                <div class="code-head">
                    <platform-segmented-control toolbar
                        class="lang-tabs"
                        density="compact"
                        .value=${this._language}
                        .items=${LANG_KEYS.map((lang) => ({
                            value: lang,
                            label: this.t(`api_console.lang_${lang}`),
                            title: this.t(`api_console.lang_${lang}`),
                        }))}
                        aria-label=${this.t('api_console.examples_tabs_aria')}
                        @change=${(e: CustomEvent) => this._setLanguage(e.detail.value)}
                    ></platform-segmented-control>
                    <platform-button toolbar variant="ghost" density="compact" @click=${() => this._copy(example)}>
                        <platform-icon name="copy" size="13"></platform-icon>
                        ${this.t('api_console.copy')}
                    </platform-button>
                </div>
                <flows-code-editor
                    class="api-code-editor"
                    language=${this._currentExampleLanguage()}
                    .value=${example}
                    .readonly=${true}
                    .showToolbar=${false}
                    .fillParent=${true}
                ></flows-code-editor>
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="file-json" size="16"></platform-icon>${this.t('api_console.request_body_title')}</h3>
                <flows-code-editor
                    class="api-json-editor"
                    language="json"
                    .value=${formatJsonPretty(body)}
                    .readonly=${true}
                    .showToolbar=${false}
                    .fillParent=${true}
                ></flows-code-editor>
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="file" size="16"></platform-icon>${this.t('api_console.file_example_title')}</h3>
                <p class="section-copy">${this.t('api_console.file_example_text')}</p>
                <flows-code-editor
                    class="api-code-editor short"
                    language="json"
                    .value=${formatJsonPretty({
                    url: 'https://example.com/invoice.pdf',
                    filename: 'invoice.pdf',
                    mediaType: 'application/pdf',
                })}
                    .readonly=${true}
                    .showToolbar=${false}
                    .fillParent=${true}
                ></flows-code-editor>
            </div>
        `;
    }

    _renderRowsTable(headers: readonly string[], rows: readonly (readonly unknown[])[]) {
        return html`
            <div class="table-wrap">
                <table>
                    <thead>
                        <tr>${headers.map((header) => html`<th scope="col">${header}</th>`)}</tr>
                    </thead>
                    <tbody>
                        ${rows.map((row) => html`
                            <tr>${row.map((cell, index) => html`<td data-label=${headers[index]}>${cell}</td>`)}</tr>
                        `)}
                    </tbody>
                </table>
            </div>
        `;
    }

    _renderFields() {
        const variables = this._variablesEntries();
        return html`
            ${this._renderHero()}
            <div class="section">
                <h3 class="section-title"><platform-icon name="split" size="16"></platform-icon>${this.t('api_console.modes_title')}</h3>
                ${this._renderRowsTable(
                    [this.t('api_console.col_mode'), this.t('api_console.col_method'), this.t('api_console.col_meaning')],
                    MODE_KEYS.map((mode) => [
                        this.t(`api_console.mode_${mode}`),
                        html`<code>${_methodForMode(mode)}${mode === 'async' ? ' + configuration.returnImmediately' : ''}</code>`,
                        this.t(`api_console.mode_${mode}_text`),
                    ]),
                )}
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="table" size="16"></platform-icon>${this.t('api_console.fields_title')}</h3>
                ${this._renderRowsTable(
                    [this.t('api_console.col_field'), this.t('api_console.col_meaning')],
                    JSON_RPC_FIELD_ROWS.map(([name, key]) => [html`<code>${name}</code>`, this.t(key)]),
                )}
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="key" size="16"></platform-icon>${this.t('api_console.variables_title')}</h3>
                <p class="section-copy">${this.t('api_console.variables_text')}</p>
                ${this._renderRowsTable(
                    [this.t('api_console.col_field'), this.t('api_console.col_meaning')],
                    VARIABLE_FIELD_ROWS.map(([name, key]) => [html`<code>${name}</code>`, this.t(key)]),
                )}
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="workflow" size="16"></platform-icon>${this.t('api_console.current_variables_title')}</h3>
                ${variables.length === 0
                    ? html`<div class="empty-note">${this.t('api_console.current_variables_empty')}</div>`
                    : this._renderRowsTable(
                        [this.t('api_console.col_key'), this.t('api_console.col_value'), this.t('api_console.col_flags')],
                        variables.map((entry) => [
                            html`<code>${entry.key}</code>`,
                            html`<code>${_visibleVariableValue(entry)}</code>`,
                            html`
                                <div class="pill-row">
                                    ${entry.secret ? html`<span class="pill">${this.t('api_console.flag_secret')}</span>` : nothing}
                                    ${entry.public ? html`<span class="pill" data-tone="accent">${this.t('api_console.flag_public')}</span>` : nothing}
                                    ${entry.title ? html`<span class="pill">${entry.title}</span>` : nothing}
                                </div>
                            `,
                        ]),
                    )}
            </div>
            <div class="section">
                <h3 class="section-title"><platform-icon name="info" size="16"></platform-icon>${this.t('api_console.system_variables_title')}</h3>
                <div class="pill-row">
                    ${SYSTEM_VARIABLE_KEYS.map((key) => html`<span class="pill">${key}</span>`)}
                </div>
                <p class="section-copy">${this.t('api_console.system_variables_text')}</p>
            </div>
        `;
    }

    _renderRunControls() {
        return html`
            <div class="content-panel">
                <div class="content-panel-head">
                    <div class="content-panel-title">
                        <platform-icon name="play" size="15"></platform-icon>
                        <span>${this.t('api_console.run_title')}</span>
                    </div>
                </div>
                <div class="content-panel-body run-form">
                    <div>
                        <div class="run-field-label">${this.t('api_console.mode_label')}</div>
                        ${this._renderModeSelector()}
                    </div>
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('api_console.run_context_label')}
                        .value=${this._contextId}
                        @change=${(e: CustomEvent) => {
                            this._contextId = typeof e.detail.value === 'string' ? e.detail.value : '';
                        }}
                    ></platform-field>
                    <platform-field
                        type="text"
                        mode="edit"
                        .label=${this.t('api_console.run_message_label')}
                        .value=${this._messageText}
                        @change=${(e: CustomEvent) => {
                            this._messageText = typeof e.detail.value === 'string' ? e.detail.value : '';
                        }}
                    ></platform-field>
                    <div>
                        <div class="run-field-label">${this.t('api_console.run_variables_label')}</div>
                        <flows-code-editor
                            class="api-json-editor compact"
                            language="json"
                            .value=${this._variablesText}
                            .readonly=${false}
                            .showToolbar=${false}
                            .fillParent=${true}
                            @change=${(e: CustomEvent) => {
                                this._variablesText = typeof e.detail.value === 'string' ? e.detail.value : '';
                            }}
                        ></flows-code-editor>
                    </div>
                    <div class="run-actions">
                        <platform-button variant="ghost" @click=${() => this._resetContext()}>
                            ${this.t('api_console.reset_context')}
                        </platform-button>
                        <platform-button variant="primary" ?disabled=${this._run.busy} @click=${() => void this._runRequest()}>
                            ${this._run.busy
                                ? html`<platform-spinner size="sm"></platform-spinner>${this.t('api_console.running')}`
                                : html`<platform-icon name="play" size="14"></platform-icon>${this.t('api_console.run')}`}
                        </platform-button>
                    </div>
                </div>
            </div>
        `;
    }

    _renderRequestPreview() {
        const variablesText = _readVariablesText(this._variablesText);
        const headers = a2aRequestHeaders({}, { stream: this._mode === 'stream' });
        const bodyText = 'error' in variablesText
            ? variablesText.error
            : formatJsonPretty(this._sampleBody());
        return html`
            <div class="content-panel">
                <div class="content-panel-head">
                    <div class="content-panel-title">
                        <platform-icon name="file-json" size="15"></platform-icon>
                        <span>${this.t('api_console.request_preview_title')}</span>
                    </div>
                    <platform-button toolbar variant="ghost" density="compact" @click=${() => this._copy(bodyText)}>
                        <platform-icon name="copy" size="13"></platform-icon>${this.t('api_console.copy')}
                    </platform-button>
                </div>
                <div class="content-panel-body">
                    <div class="request-header-grid">
                        <div class="request-header">
                            <span>${this.t('api_console.request_method')}</span>
                            <code>POST ${this._endpointPath()}</code>
                        </div>
                        <div class="request-header">
                            <span>${this.t('api_console.request_accept')}</span>
                            <code>${headers.Accept}</code>
                        </div>
                        <div class="request-header">
                            <span>${this.t('api_console.request_content_type')}</span>
                            <code>${headers['Content-Type']}</code>
                        </div>
                        <div class="request-header">
                            <span>${this.t('api_console.request_credentials')}</span>
                            <code>same-origin</code>
                        </div>
                    </div>
                    <flows-code-editor
                        class="api-json-editor"
                        language="json"
                        .value=${bodyText}
                        .readonly=${true}
                        .showToolbar=${false}
                        .fillParent=${true}
                    ></flows-code-editor>
                </div>
            </div>
        `;
    }

    _resultTabs(result: unknown) {
        if (!result) {
            return ['response'];
        }
        const tabs = ['response', 'headers', 'full'];
        if (_resultStreamEvents(result).length > 0) {
            tabs.splice(1, 0, 'events', 'raw');
        } else {
            tabs.splice(2, 0, 'raw');
        }
        if (_resultPollExchanges(result).length > 0) {
            tabs.push('polls');
        }
        return tabs;
    }

    _resultTabIcon(tab: unknown) {
        if (tab === 'headers') {
            return 'list';
        }
        if (tab === 'events') {
            return 'trace-timeline';
        }
        if (tab === 'raw') {
            return 'file-text';
        }
        if (tab === 'polls') {
            return 'refresh';
        }
        if (tab === 'full') {
            return 'trace-json';
        }
        return 'file-json';
    }

    _visibleResultView(result: unknown) {
        const tabs = this._resultTabs(result);
        if (tabs.includes(this._resultView)) {
            return this._resultView;
        }
        return tabs[0];
    }

    _renderStatusStrip(result: unknown) {
        const response = _resultResponse(result);
        const record = isPlainObject(result) ? result : null;
        const status = response && typeof response.status === 'number' ? response.status : 0;
        const tone = status >= 200 && status < 300 ? 'ok' : 'error';
        const state = record !== null && typeof record.terminal_state === 'string' && record.terminal_state.length > 0
            ? record.terminal_state
            : this.t('api_console.value_empty');
        const taskId = record !== null && typeof record.task_id === 'string' && record.task_id.length > 0
            ? record.task_id
            : this.t('api_console.value_empty');
        const contextId = record !== null && typeof record.context_id === 'string' && record.context_id.length > 0
            ? record.context_id
            : this.t('api_console.value_empty');
        const contentType = response && typeof response.content_type === 'string' && response.content_type.length > 0
            ? response.content_type
            : this.t('api_console.value_empty');
        return html`
            <div class="status-strip">
                <div class="status-item" data-tone=${tone}>
                    <b>${this.t('api_console.http_status')}</b>
                    <span>${status}</span>
                </div>
                <div class="status-item">
                    <b>${this.t('api_console.content_type')}</b>
                    <code>${contentType}</code>
                </div>
                <div class="status-item">
                    <b>${this.t('api_console.task_id')}</b>
                    <code>${taskId}</code>
                </div>
                <div class="status-item">
                    <b>${this.t('api_console.context_id')}</b>
                    <code>${contextId}</code>
                </div>
                <div class="status-item">
                    <b>${this.t('api_console.a2a_state')}</b>
                    <code>${state}</code>
                </div>
                <div class="status-item">
                    <b>${this.t('api_console.event_count')}</b>
                    <span>${String(_resultStreamEvents(result).length)}</span>
                </div>
            </div>
        `;
    }

    _renderAssistantSummary(result: unknown) {
        const record = isPlainObject(result) ? result : null;
        const responseText = record !== null && typeof record.response_text === 'string' ? record.response_text.trim() : '';
        const reasoningText = record !== null && typeof record.reasoning_text === 'string' ? record.reasoning_text.trim() : '';
        return html`
            <div>
                <div class="run-field-label">${this.t('api_console.assistant_text_title')}</div>
                ${responseText.length > 0
                    ? html`<div class="assistant-response">${responseText}</div>`
                    : html`<div class="empty-note">${this.t('api_console.result_no_text')}</div>`}
            </div>
            ${reasoningText.length > 0
                ? html`
                    <div>
                        <div class="run-field-label">${this.t('api_console.reasoning_text_title')}</div>
                        <div class="assistant-response">${reasoningText}</div>
                    </div>
                `
                : nothing}
        `;
    }

    _renderResultInspector(compact = false) {
        const result = isPlainObject(this._result) ? this._result : null;
        const errorText = typeof this._lastError === 'string' ? this._lastError : '';
        if (errorText.length > 0) {
            return html`
                <div class="content-panel">
                    <div class="content-panel-head">
                        <div class="content-panel-title">
                            <platform-icon name="alert-triangle" size="15"></platform-icon>
                            <span>${this.t('api_console.result_title')}</span>
                        </div>
                    </div>
                    <div class="content-panel-body">
                        <div class="result-box error-box">${errorText}</div>
                    </div>
                </div>
            `;
        }
        if (!result) {
            return html`
                <div class="content-panel">
                    <div class="content-panel-head">
                        <div class="content-panel-title">
                            <platform-icon name="code" size="15"></platform-icon>
                            <span>${this.t('api_console.response_inspector_title')}</span>
                        </div>
                    </div>
                    <div class="content-panel-body">
                        <div class="empty-note">${this.t('api_console.result_empty')}</div>
                    </div>
                </div>
            `;
        }
        const tabs = this._resultTabs(result);
        const view = this._visibleResultView(result);
        const payload = _resultViewPayload(result, view);
        const editorValue = _displayJson(payload);
        const language = view === 'raw' && typeof payload === 'string' ? 'text' : 'json';
        const editorClass = compact ? 'api-json-editor compact' : 'api-json-editor tall';
        return html`
            <div class="content-panel response-inspector">
                <div class="content-panel-head">
                    <div class="content-panel-title">
                        <platform-icon name="code" size="15"></platform-icon>
                        <span>${this.t('api_console.response_inspector_title')}</span>
                    </div>
                    <platform-button toolbar variant="ghost" density="compact" @click=${() => this._copy(editorValue)}>
                        <platform-icon name="copy" size="13"></platform-icon>${this.t('api_console.copy')}
                    </platform-button>
                </div>
                <div class="content-panel-body">
                    ${this._renderStatusStrip(result)}
                    ${this._renderAssistantSummary(result)}
                    <platform-segmented-control
                        class="response-tabs"
                        full-width
                        density="compact"
                        .value=${view}
                        .items=${tabs.map((tab) => ({
                            value: tab,
                            icon: this._resultTabIcon(tab),
                            label: this.t(`api_console.result_tab_${tab}`),
                            title: this.t(`api_console.result_tab_${tab}`),
                        }))}
                        aria-label=${this.t('api_console.response_tabs_aria')}
                        @change=${(e: CustomEvent) => this._setResultView(e.detail.value)}
                    ></platform-segmented-control>
                    <flows-code-editor
                        class=${editorClass}
                        language=${language}
                        .value=${editorValue}
                        .readonly=${true}
                        .showToolbar=${false}
                        .fillParent=${true}
                    ></flows-code-editor>
                </div>
            </div>
        `;
    }

    _renderRunPanelBody() {
        return html`
            ${this._renderRunControls()}
            ${this._renderResultInspector(true)}
        `;
    }

    _renderRun() {
        return html`
            ${this._renderHero()}
            <div class="section">
                <h3 class="section-title"><platform-icon name="play" size="16"></platform-icon>${this.t('api_console.run_title')}</h3>
                <p class="section-copy">${this.t(`api_console.run_text_${this._mode}`)}</p>
            </div>
            <div class="run-workbench">
                <div class="run-column">
                    ${this._renderRunControls()}
                    ${this._renderRequestPreview()}
                </div>
                <div class="run-column">
                    ${this._renderResultInspector(false)}
                </div>
            </div>
        `;
    }

    _renderMain() {
        if (this._activeTab === 'examples') {
            return this._renderExamples();
        }
        if (this._activeTab === 'fields') {
            return this._renderFields();
        }
        if (this._activeTab === 'run') {
            return this._renderRun();
        }
        return this._renderStart();
    }

    _renderLiveAside() {
        if (this._activeTab === 'run') {
            return '';
        }
        return html`
            <div class="api-live">
                <div class="section">
                    <h3 class="section-title"><platform-icon name="play" size="16"></platform-icon>${this.t('api_console.live_title')}</h3>
                    <p class="section-copy">${this.t('api_console.live_text')}</p>
                    ${this._renderRunPanelBody()}
                </div>
            </div>
        `;
    }

    override renderBody() {
        this._ensureDefaults();
        const shellClass = this._activeTab === 'run' ? 'api-console-shell run-focused' : 'api-console-shell';
        return html`
            <div class=${shellClass}>
                <aside class="api-side">
                    ${this._mobile.matches ? html`
                        <details>
                            <summary>${this.t('api_console.connection_details')}</summary>
                            ${this._renderEndpointCard()}
                        </details>
                    ` : this._renderEndpointCard()}
                    ${this._renderNav()}
                </aside>
                <main class="api-main">
                    ${this._renderMain()}
                </main>
                ${this._renderLiveAside()}
            </div>
        `;
    }
}

customElements.define('flows-api-console-modal', FlowsApiConsoleModal);
registerModalKind(FlowsApiConsoleModal.modalKind, 'flows-api-console-modal');
