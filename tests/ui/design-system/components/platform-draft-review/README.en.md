# Draft review

## Purpose

Review a proposed edit where the user is working. The host editor owns the document and its history.

## When to use

Bind an immutable object to the `revision` property of one `platform-draft-review`. Call `reviewChanges` after rendering with the same object. Supply a new object for every edit.

## When not to use

Publishing, irreversible actions and permission checks belong to the owning service. This component only returns a decision.

## Variants and states

Field changes render as expandable comparisons. For a code editor, mark one field as `sourceCode` and provide `previewCode`. The callback receives comparison rows and an original line number, then `undefined` on exit. The app can collapse an overlapping chat on `draft-review-start`.

Both `accepted` and `rejected` cover the whole proposal. Replacing the revision or removing the host resolves to `stale`. Aborting returns `cancelled`. Recheck the revision before writing.

## Keyboard and accessibility

Tab moves between controls. Enter and Space activate buttons. A live status announces the current change. Icon buttons keep their accessible names.

## Mobile

The header hides secondary labels and counts at narrow widths. Commands stay available as the user scrolls through code.

## Short example

```ts
import { reviewChanges } from '@platform/lib/components/platform-draft-review.js';

const changes = [{ label: 'Title', before: 'FAQ', after: 'Help' }];
const decision = await reviewChanges(revision, changes, signal);
if (decision === 'accepted' && !signal.aborted && revision === current()) {
    applyToDraft(changes);
}
```

## Visual demonstration

The Playwright gallery opens a comparison in `default`, collapses the details and rejects the proposal. See `node-editors.spec.ts` for the CodeMirror integration.
