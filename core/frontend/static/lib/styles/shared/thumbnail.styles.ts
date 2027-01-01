import { css } from 'lit';

/** The frame owns the crop. A placeholder and its replacement occupy the same space. */
export const thumbnailFrame = css`
    box-sizing: border-box;
    flex: none;
    border-radius: var(--radius-sm);
    overflow: hidden;
    object-fit: cover;
`;

export function thumbnail(size: 28 | 32 | 40 | 56 | 84) {
    return css`
        ${thumbnailFrame}
        width: ${size}px;
        height: ${size}px;
    `;
}

export const thumbnailImage = css`
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
`;
