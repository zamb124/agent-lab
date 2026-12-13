import { describe, it, expect } from 'vitest';
import {
    DEFAULT_PLACEHOLDER_AVATAR_COLLECTION,
    PLACEHOLDER_NON_PERSON_COLLECTION,
    PLACEHOLDER_MEETING_COLLECTION,
    getPlaceholderAvatarUrl,
    resolveAvatarImageSrc,
} from '@platform/lib/utils/placeholder-avatar.js';

describe('placeholder-avatar', () => {
    it('getPlaceholderAvatarUrl: одинаковый seed даёт одинаковый URL', () => {
        const a = getPlaceholderAvatarUrl('user_abc');
        const b = getPlaceholderAvatarUrl('user_abc');
        expect(a).toBe(b);
        expect(a.startsWith('data:image/svg+xml,')).toBe(true);
        expect(decodeURIComponent(a)).not.toContain('user_abc');
    });

    it('keeps names and markup from the seed out of the image', () => {
        const seed = '<script>private_label</script>';
        const svg = decodeURIComponent(getPlaceholderAvatarUrl(seed));
        expect(svg).not.toContain('private_label');
        expect(svg).not.toContain('<script');
        expect(svg).toContain('viewBox="0 0 64 64"');
    });

    it('getPlaceholderAvatarUrl: пустой seed — throw', () => {
        expect(() => getPlaceholderAvatarUrl('')).toThrow();
    });

    it('getPlaceholderAvatarUrl: неизвестная collection — throw', () => {
        expect(() => getPlaceholderAvatarUrl('x', { collection: 'nope' })).toThrow();
    });

    it('getPlaceholderAvatarUrl: коллекции notion и vibrent', () => {
        const n = getPlaceholderAvatarUrl('u1', { collection: 'notion' });
        const v = getPlaceholderAvatarUrl('u1', { collection: 'vibrent' });
        expect(n).not.toBe(v);
    });

    it('getPlaceholderAvatarUrl: toon / 3d / upstream (не memo)', () => {
        const icons = ['toon', '3d', 'upstream', 'memo'].map(collection => getPlaceholderAvatarUrl('c1', { collection }));
        expect(new Set(icons).size).toBe(4);
        expect(icons.every(icon => icon.startsWith('data:image/svg+xml,'))).toBe(true);
        expect(PLACEHOLDER_NON_PERSON_COLLECTION).toBe('toon');
        expect(PLACEHOLDER_MEETING_COLLECTION).toBe('upstream');
    });

    it('DEFAULT_PLACEHOLDER_AVATAR_COLLECTION совпадает с дефолтом getPlaceholderAvatarUrl', () => {
        expect(DEFAULT_PLACEHOLDER_AVATAR_COLLECTION).toBe('memo');
    });

    it('resolveAvatarImageSrc: непустой avatarUrl после trim — remote', () => {
        const r = resolveAvatarImageSrc({ avatarUrl: '  https://example.com/a.png  ', seed: 'u' });
        expect(r.kind).toBe('remote');
        expect(r.src).toBe('https://example.com/a.png');
    });

    it('resolveAvatarImageSrc: платформенный download URL — вариант sm!sq', () => {
        const r = resolveAvatarImageSrc({
            avatarUrl: '/sync/api/v1/files/download/file_1',
            seed: 'u',
        });
        expect(r.kind).toBe('remote');
        expect(r.src).toBe('/sync/api/v1/files/download/file_1?v=sm%21sq');
    });

    it('resolveAvatarImageSrc: нет URL — placeholder с seed', () => {
        const r = resolveAvatarImageSrc({ avatarUrl: null, seed: 'user_x' });
        expect(r.kind).toBe('placeholder');
        expect(r.src).toBe(getPlaceholderAvatarUrl('user_x'));
    });

    it('resolveAvatarImageSrc: пустой seed без URL — throw', () => {
        expect(() => resolveAvatarImageSrc({ avatarUrl: '', seed: '' })).toThrow();
    });

    it('resolveAvatarImageSrc: args не объект — throw', () => {
        expect(() => Reflect.apply(resolveAvatarImageSrc, null, [null])).toThrow();
    });
});
