function luminance(rgb: string): number {
    const channels = rgb.match(/\d+/g);
    if (!channels || channels.length !== 3) throw new Error(`Opaque color expected, got ${rgb}`);
    const linear = channels.map((part) => {
        const c = Number(part) / 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    const [r, g, b] = linear;
    if (r === undefined || g === undefined || b === undefined) throw new Error('Missing color channel');
    return r * 0.2126 + g * 0.7152 + b * 0.0722;
}

export function contrast(foreground: string, background: string): number {
    const a = luminance(foreground);
    const b = luminance(background);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}
