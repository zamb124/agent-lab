import path from 'node:path';
import { fileURLToPath } from 'node:url';

// MapLibre and its worker share a binary format. Resolve the same release for builds and browser tests.
const dist = path.dirname(fileURLToPath(import.meta.resolve('maplibre-gl')));
export const vendorAssets = new Map(
    ['maplibre-gl-worker.mjs', 'maplibre-gl.css'].map(file => [`vendor/maplibre/${file}`, path.join(dist, file)]),
);
