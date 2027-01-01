import { css } from 'lit';

type IconTileSize = 24 | 28 | 32 | 36 | 40 | 44 | 48 | 56 | 64;

/** Non-interactive pictogram backing. Include the border in the chosen footprint. */
export function iconTile(size: IconTileSize) {
    const radius = size <= 28 ? css`border-radius: var(--radius-sm);`
        : size <= 44 ? css`border-radius: var(--radius-md);` : css`border-radius: var(--radius-lg);`;
    return css`${tileFrame(size)} ${radius}`;
}

export function roundTile(size: IconTileSize | 96) {
    return css`${tileFrame(size)} border-radius: 50%;`;
}

function tileFrame(size: IconTileSize | 96) {
    return css`
        display: inline-flex;
        flex: none;
        align-items: center;
        justify-content: center;
        box-sizing: border-box;
        width: ${size}px;
        height: ${size}px;
    `;
}
