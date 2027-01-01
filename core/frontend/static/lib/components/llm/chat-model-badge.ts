import { statusDot } from '../../styles/shared/badge.styles.js';
import { css, html, nothing } from 'lit';
import { REASONING_ARTIFACT_NAME, RESPONSE_ARTIFACT_NAME } from '../../a2a/constants.js';
import type { A2aAccumulatedTask } from '../../a2a/a2a-task-accumulator.js';
import { isPlainRecord } from '../../events/payload.js';
import { flowUIGlyph } from '../../flow-ui/utils/glyph.js';
import { flowUIText } from '../../flow-ui/utils/text.js';
import { parseLlmSelection } from './llm-selection.js';
import { LINNEX_LLM_PROVIDER, modelChoice } from './model-choice.js';
import { modelDisplayName, sameSelection } from './model-registry.js';
import type { FlowUIConversation } from '../../flow-ui/components/flow-ui-conversation.js';

function modelIdentity(metadata: unknown) {
    if (!isPlainRecord(metadata)) return null;
    const selection = parseLlmSelection({ provider: metadata.provider, model: metadata.model });
    return selection && modelChoice(selection) === 'fixed' && selection.model !== 'auto' ? selection : null;
}

/** Never substitute the requested preference for the model that produced the output. */
function replyModel(task: A2aAccumulatedTask | null, live: boolean) {
    if (!task) return null;
    for (let i = task.artifacts.length - 1; i >= 0; i--) {
        const artifact = task.artifacts[i];
        // A tool can pause a turn for user input. Do not revive the preceding stream on resume.
        if (live && typeof artifact?.name === 'string' && artifact.name.startsWith('tool_call:')) break;
        if (artifact && (artifact.name === RESPONSE_ARTIFACT_NAME || (live && artifact.name === REASONING_ARTIFACT_NAME))) {
            return modelIdentity(artifact.metadata);
        }
    }
    const message = isPlainRecord(task.status) ? task.status.message : null;
    return isPlainRecord(message) && message.role === 'ROLE_AGENT' ? modelIdentity(message.metadata) : null;
}

export function chatModelBadge(
    { host, settings }: Pick<FlowUIConversation, 'host' | 'settings'>,
    locale: string, taskId: string | null, live = false,
) {
    if (settings.show_model === false || !host || !taskId) return nothing;
    const { store, llmSelection, modelOptions } = host;
    if (live && (!store.taskRunning || store.resumingTaskId === taskId
        || (store.pending && store.pending.createdTaskId !== taskId))) return nothing;
    const identity = replyModel(store.task(taskId), live);
    if (!identity) return nothing;
    const { provider, model } = identity;
    const option = modelOptions.find(({ selection }) => selection && (sameSelection(selection, identity)
        || (selection.provider === LINNEX_LLM_PROVIDER && selection.model === `${provider}:${model}`)));
    const label = option?.label ?? modelDisplayName(model);
    const description = flowUIText(locale, live ? 'model_running' : 'model_answered', { model: label });
    const title = label === model ? description : `${description} · ${model}`;
    if (!live) return html`<span class="chat-model" role="img" aria-label=${description} title=${title}>
        ${flowUIGlyph('sparkle', 13, host.platformUiOrigin)}
        <bdi class="model-name">${label}</bdi>
    </span>`;
    const automatic = host.modelPicker && host.client?.canSelectChatModel
        && (!llmSelection || (llmSelection !== 'invalid' && modelChoice(llmSelection) === 'free'));
    const mode = automatic ? flowUIText(locale, 'model_auto') : null;
    const info = [option?.providerLabel, mode].filter(Boolean).join(' · ');
    const prefix = label === model ? model.lastIndexOf('/') + 1 : 0;
    return html`<button type="button" class="chat-model" data-live popovertarget="active-model"
        aria-label=${mode ? `${description} · ${mode}` : description} title=${title}>
        <span class="model-pulse" aria-hidden="true"></span>
        <bdi class="model-name" aria-live="polite">${prefix && prefix < label.length
            ? html`<span class="model-prefix">${label.slice(0, prefix)}</span>${label.slice(prefix)}` : label}</bdi>
        ${mode ? html`<span class="model-auto">${mode}</span>` : nothing}
    </button>
    <div id="active-model" popover="auto">
        <strong>${description}</strong>
        ${label !== model ? html`<bdi>${model}</bdi>` : nothing}
        ${info ? html`<span>${info}</span>` : nothing}
    </div>`;
}

export const chatModelStyles = css`
    .chat-model {
        display: inline-flex; min-width: 0; align-items: center; gap: 5px;
        color: var(--flow-ui-text-secondary); font-size: 12px; font-weight: 500; line-height: 1.35;
        margin-inline: 6px; max-width: calc(100% - 12px); box-sizing: border-box;
    }
    .chat-model .fu-glyph { filter: var(--flow-ui-glyph-filter); opacity: .7; flex: none; }
    .model-name { overflow-wrap: anywhere; }
    .chat-model[data-live] {
        cursor: pointer; font-family: inherit; margin-block: 3px;
        color: var(--flow-ui-accent); font-size: var(--flow-ui-font-size-sm); font-weight: 570;
        padding: 5px 10px 5px 12px; gap: 9px; border-radius: var(--flow-ui-radius-full);
        background: color-mix(in srgb, currentColor 8%, transparent);
        border: 1px solid color-mix(in srgb, currentColor 16%, transparent);
    }
    .chat-model[data-live]:hover { background: color-mix(in srgb, currentColor 13%, transparent); }
    .chat-model:focus-visible { outline: var(--flow-ui-focus-outline); }
    .chat-model[data-live] .model-name { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    @media (pointer: coarse), (max-width: 520px) {
        .chat-model[data-live] { position: relative; }
        .chat-model[data-live]::after {
            content: ''; position: absolute; inset-inline: 0; inset-block: calc((100% - var(--flow-ui-tap)) / 2);
        }
    }
    @container (max-width: 400px) {
        .chat-model .model-prefix { display: none; }
        .chat-model[data-live] { margin-inline: 2px; padding-inline: 9px; gap: 7px; }
    }
    @container (max-width: 360px) {
        .chat-model .model-auto { display: none; }
    }
    #active-model {
        width: max-content; max-width: min(320px, 100vw - 32px); box-sizing: border-box;
        padding: 10px 14px; border-radius: var(--flow-ui-radius-lg); border: 1px solid var(--flow-ui-border);
        color: var(--flow-ui-text-secondary); background: var(--flow-ui-panel-strong);
        box-shadow: var(--flow-ui-composer-shadow); font-size: var(--flow-ui-font-size-sm);
        overflow-wrap: anywhere; line-height: 1.5;
    }
    #active-model:popover-open { display: grid; gap: 2px; }
    #active-model strong { font-weight: 600; color: var(--flow-ui-text); }
    @supports (position-area: top) {
        #active-model { margin: 8px; inset: auto; position-area: top span-all; justify-self: anchor-center; position-try-fallbacks: flip-block; }
    }
    .model-auto {
        font-size: 11px; font-weight: 500; color: var(--flow-ui-text-secondary); padding-inline-start: 8px;
        border-inline-start: 1px solid color-mix(in srgb, var(--flow-ui-accent) 25%, transparent);
    }
    .model-pulse {
        ${statusDot}
        position: relative;
        background: currentColor;
    }
    .model-pulse::before {
        content: ''; position: absolute; inset: -3px; border-radius: inherit; background: currentColor; opacity: .18;
    }
    @media (prefers-reduced-motion: no-preference) {
        .model-pulse::before { animation: model-pulse 2s ease-in-out infinite alternate; }
        @keyframes model-pulse {
            from { opacity: .12; transform: scale(.8); }
            to { opacity: .28; transform: scale(1.2); }
        }
    }
`;
