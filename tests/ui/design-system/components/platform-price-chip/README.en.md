# Company pricing

## Purpose

This badge shows what an action costs the active company. For recording, the card includes the rate per minute, a 20-minute example and the separate call rate. Viewing a price never authorizes a charge or changes the setting.

## When to use

Place `platform-price-chip` beside a setting name or before a paid command. Specify the action with `action`. Use `detailed` on the pricing page or `compact` next to a labeled control in a narrow toolbar. The accessible name retains the action and status.

## When not to use

Keep the badge outside buttons, links and labels. Do not pass an amount, multiplier, credential, balance or payer ID. Use the original receipt to explain a past charge. The current rate may have changed.

## Variants and states

The `default` gallery example shows recording. Use `speech` for capture and recognition together, and `sandbox` for the shared allowance. When editing speech or search settings, `provider` selects an offer from Billing. Use `external` for direct provider billing and `restricted` to keep contract details private. Unavailable rates are distinct from confirmed free usage.

For a model, set `action="model"`. Bind `.modelRoute` to `selectedPaymentRoute` for a chat or `stepRoute` for a step. For inheritance, specify the `capability`, such as `llm_summarize` for a summary. Billing resolves that capability for the current company. The `free` state covers only the selected model. Use `modelOptionBadge` for list options.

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

Open `default` in the gallery and hover over the rate. The example company pays ₽1.50 for 20 minutes of recording. In the product Billing supplies the current company’s rates. The gallery test is in `playwright.spec.py`.
