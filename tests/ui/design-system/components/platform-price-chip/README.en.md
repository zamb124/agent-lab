# Company pricing

## Purpose

This badge shows what an action costs the active company. For recording, the card includes the rate per minute, a 20-minute example and the separate call rate. Viewing a price never authorizes a charge or changes the setting.

## When to use

Use `platform-price-chip` beside a setting and `detailed` in the pricing list. The tag always opens the price breakdown. A green check on the tag indicates a free action.

In toolbars, include `priceActionStyles` from `@platform/lib/styles/shared/price-action.styles.js`. Put the command first and the `compact` chip second inside a `.price-action` wrapper. Each control has its own focus and tap target.

## When not to use

Keep the badge outside buttons, links and labels. Do not pass an amount, multiplier, credential, balance or payer ID. Use the original receipt to explain a past charge. The current rate may have changed.

## Variants and states

The `default` gallery example shows recording. Use `speech` for capture and recognition together, and `sandbox` for the shared allowance. When editing speech or search settings, `provider` selects an offer from Billing. Use `external` for direct provider billing and `restricted` to keep contract details private. Unavailable rates are distinct from confirmed free usage.

For a model, set `action="model"`. Bind `.modelRoute` to `selectedPaymentRoute` for a chat or `stepRoute` for a step. For inheritance, specify the `capability`, such as `llm_summarize` for a summary. Billing resolves that capability for the current company. The `free` state covers only the selected model. Use `modelOptionBadge` for list options.

For search, use `action="retrieval"` and bind `.retrieval` to the search request options. Billing supplies effective defaults for omitted options. In `text-only` mode, the badge shows free text search and a separate comparison with semantic search rates.

The authenticated session determines the company. Changing company or user clears the old rates. A late response cannot replace a newer quote.

## Keyboard and accessibility

Tab to the badge. Read the company, plan, billing unit and example. Escape dismisses the card. The adjacent switch stays unchanged.

## Mobile

Tap the badge to open the breakdown. On narrow screens the card appears above or below the trigger. Tap outside to close it.

## Short example

```html
<platform-price-chip action="recording"></platform-price-chip>
<platform-switch aria-label="Record meeting"></platform-switch>
```

Import `@platform/lib/components/platform-price-chip.js`. The shared shell registers `frontend/billing_quotes` once.

## Visual demonstration

Sign in to a company, open `default` and hover over the badge. The gallery requests the current company’s rate per minute and a 20-minute example from Billing. Signed-out visitors see no amounts. The test in `playwright.spec.py` checks both amounts against the Billing response.
