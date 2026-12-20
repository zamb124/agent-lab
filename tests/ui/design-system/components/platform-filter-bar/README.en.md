# Filter bar

## Purpose

`platform-filter-bar` keeps search visible and collapses additional filters in narrow containers.

## When to use

Use it above a list of documents or tasks when readers can narrow a search by author, project or date.

## When not to use

Use a single field for search alone. Record editing needs a separate save flow.

## Variants and states

Place the query in `search`, filters in the default slot, guidance in `hint` and actions in `actions`. Add `grid` for a grid of fields. The parent list applies the filters and passes their count in `activeCount`.

## Keyboard and accessibility

Enter and Space toggle the Filters button. It exposes `aria-expanded`. Calling `collapse()` restores focus to the visible toggle if focus was inside the bar.

## Mobile

The container width determines the layout. Fields stay mounted and retain values when collapsed.

## Short example

```html
<platform-filter-bar active-count="1">
  <platform-field slot="search" mode="edit" label="Search"></platform-field>
  <platform-field mode="edit" label="Author" value="Anna"></platform-field>
</platform-filter-bar>
```

## Visual demonstration

At 390 px, select Filters to reveal the selected author below the search field.
