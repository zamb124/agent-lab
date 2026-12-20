import { isNativeAppShell } from '@platform/lib/utils/native-app-shell.js';

// Linnex and Linnex Agents expose account information only.
export const billingReadOnly = isNativeAppShell();
