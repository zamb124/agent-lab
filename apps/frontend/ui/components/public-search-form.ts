import { css, html, nothing } from 'lit';
import { createRef } from 'lit/directives/ref.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import { formatFileSize } from '@platform/lib/utils/format-file-size.js';
import { resolveFileIconKey } from '@platform/lib/utils/file-icons.js';
import { fileListToPublicSearchFiles } from '../_helpers/public-search-files.js';
import '@platform/lib/components/platform-icon.js';

import { SEARCH_MODES, SEARCH_QUERY_LIMIT, type PublicSearchMode } from '../_helpers/public-search-route.js';

export const publicSearchStyles = css`
    .search-shell:focus-within {
        outline: var(--focus-outline);
    }
    input[type='search'] {
        min-width: 0;
        height: 54px;
        border: 0;
        outline: none;
        background: transparent;
        font: 500 20px/1.25 var(--font-sans);
        letter-spacing: 0;
    }
    @media (max-width: 768px) {
        .search-shell .tool-row {
            display: grid;
            grid-template-columns: minmax(0, 1fr) auto;
            align-items: center;
            gap: var(--space-1);
            padding-top: var(--space-1);
        }
        .search-shell .mode-group {
            display: grid;
            grid-template-columns: auto minmax(min-content, 1.4fr) minmax(min-content, 1fr);
            gap: var(--space-1);
        }
        .search-shell .mode-chip {
            justify-content: center;
            font-family: var(--font-sans);
            font-size: var(--text-sm);
            text-transform: none;
            letter-spacing: var(--tracking-normal);
            min-height: var(--control-height);
            height: auto;
            white-space: normal;
            line-height: var(--leading-tight);
            padding: var(--space-1);
            min-width: var(--control-height);
            overflow-wrap: normal;
        }
        .mode-chip platform-icon { display: none; }
        .search-shell .icon-tool {
            width: var(--control-height);
            height: var(--control-height);
        }
        .search-shell .file-name { max-width: 11rem; }
    }
    @media (max-width: 360px) {
        .search-shell .mode-chip { padding-inline: calc(var(--space-1) / 2); }
    }
`;

interface SearchForm {
    query: string;
    mode: PublicSearchMode;
    followup?: boolean;
    onEscape?: () => boolean;
    placeholder: string;
    files: File[];
    inlineFiles?: boolean;
    t: (key: string) => string;
    onInput: (query: string) => void;
    onMode: (mode: PublicSearchMode) => void;
    onFiles: (files: File[]) => void;
    onFileError: (message: string) => void;
    onSubmit: (event: Event) => void;
}

export function renderPublicSearchForm(props: SearchForm) {
    const { t } = props;
    const inputRef = createRef<HTMLInputElement>();
    function pickFiles(event: Event) {
        if (!(event.target instanceof HTMLInputElement)) return;
        try {
            const files = fileListToPublicSearchFiles(event.target.files);
            if (files.length > 0) props.onFiles([...props.files, ...files]);
        } catch (error) {
            props.onFileError(error instanceof Error ? error.message : String(error));
        } finally {
            event.target.value = '';
        }
    }
    const fileTool = html`
        <div class="side-tools" aria-label=${t('landing.search_page.tools_group')}>
            ${renderFileInput({
                dataRole: 'public-search-files', inputRef,
                multiple: true,
                onChange: pickFiles,
            })}
            <button
                class="icon-tool"
                type="button"
                title=${t('landing.search_page.files_tool')}
                aria-label=${t('landing.search_page.files_tool')}
                @click=${() => inputRef.value?.click()}
            >
                <platform-icon name="paperclip" size="17"></platform-icon>
            </button>
        </div>
    `;
    return html`
        <form class="search-shell" @submit=${props.onSubmit}>
            <div class="search-line">
                <span class="search-icon"><platform-icon name=${props.followup ? 'reply' : 'search'} size="22"></platform-icon></span>
                <input
                    type="search"
                    data-role="public-search-input"
                    autocomplete="off"
                    maxlength=${SEARCH_QUERY_LIMIT}
                    enterkeyhint="search"
                    spellcheck="true"
                    .value=${props.query}
                    placeholder=${props.placeholder}
                    aria-label=${props.followup ? t('landing.search_page.followup') : t('landing.search_page.input_aria')}
                    @keydown=${(event: KeyboardEvent) => {
                        if (event.key === 'Escape' && !event.isComposing && props.onEscape?.()) event.preventDefault();
                    }}
                    @input=${(event: Event) => { if (event.target instanceof HTMLInputElement) props.onInput(event.target.value); }}
                />
                ${props.inlineFiles ? fileTool : nothing}
                <button class="send-button" type="submit" aria-label=${props.followup ? t('landing.search_page.ask') : t('landing.search_page.submit')}>
                    <platform-icon name="send" size="18"></platform-icon>
                </button>
            </div>
            <div class="tool-row">
                <div class="mode-group" role="group" aria-label=${t('landing.search_page.mode_group')}>
                    ${SEARCH_MODES.map((mode) => html`
                        <button
                            class="mode-chip"
                            type="button"
                            aria-pressed=${String(mode.key === props.mode)}
                            @click=${() => props.onMode(mode.key)}
                        >
                            <platform-icon name=${mode.icon} size="15"></platform-icon>
                            <span>${t(mode.label)}</span>
                        </button>
                    `)}
                </div>
                ${props.inlineFiles ? nothing : fileTool}
            </div>
            ${props.files.length === 0 ? nothing : html`
                <div class="file-list" role="list" aria-label=${t('landing.search_page.selected_files')}>
                    ${props.files.map((file, index) => html`
                        <div class="file-chip" role="listitem">
                            <platform-icon file-icon name=${resolveFileIconKey(file.name, file.type)} size="18"></platform-icon>
                            <span class="file-label">
                                <span class="file-name" title=${file.name}>${file.name}</span>
                                <span class="file-size">${formatFileSize(file.size)}</span>
                            </span>
                            <button
                                class="file-remove"
                                type="button"
                                title=${t('landing.search_page.remove_file')}
                                aria-label=${t('landing.search_page.remove_file') + ' ' + file.name}
                                @click=${() => props.onFiles(props.files.filter((_, i) => i !== index))}
                            >
                                <platform-icon name="close" size="14"></platform-icon>
                            </button>
                        </div>
                    `)}
                </div>
            `}
        </form>
    `;
}
