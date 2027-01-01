import { css, type CSSResult } from 'lit';

/** Keep the preferred track width until the panel is narrower than one column.
 * auto-fit stretches occupied tracks, auto-fill reserves room for empty ones.
 */
export function responsiveColumns(mode: 'auto-fit' | 'auto-fill', width: number | CSSResult, unit: 'px' | 'rem' = 'px') {
    const repeat = mode === 'auto-fit' ? css`auto-fit` : css`auto-fill`;
    const minimum = typeof width !== 'number' ? width : unit === 'rem' ? css`${width}rem` : css`${width}px`;
    return css`grid-template-columns: repeat(${repeat}, minmax(min(100%, ${minimum}), 1fr));`;
}
