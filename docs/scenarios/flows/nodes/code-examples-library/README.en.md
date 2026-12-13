# How to insert a ready-made code example into a node

**What for:** this guide shows how to insert a ready-made verified example into node code — no need to memorize platform methods.

**Problems it solves:** an empty editor is intimidating and reading docs is slow. The examples library shows working scenarios — HTTP requests, files, tool calls — with descriptions and previews, and inserts the code right into the editor.

**Result:** the example is inserted at the editor cursor and is ready to run.

## Step 1. Open the examples library

In the node code editor, find the «Examples» button with a sparkles icon in the right side of the toolbar — next to the docs button. It opens the library of ready-made verified scenarios for the node's current language.

![Open the examples library](code-examples-library--01-examples-button-in-toolbar.png)

## Step 2. Pick a category or search examples

The modal opens on the «All examples» showcase: the best verified scenarios come first — popular ones are starred. On the left — categories with example counts for focused navigation, on top — search across names, descriptions, tags and even the example code itself.

![Pick a category or search examples](code-examples-library--02-examples-modal-three-columns.png)

## Step 3. Filter examples by category

Click a category on the left — for example «Data & ETL»: the showcase instantly narrows to scenarios of that topic — validation, CSV, aggregations, reports. The number next to a category shows how many examples it holds. Return to «All examples» to see the whole library again.

![Filter examples by category](code-examples-library--03-examples-category-filter.png)

## Step 4. Find the example you need with live search

Type a word from your task — for example «json»: the list instantly narrows down to matching examples across all categories at once. Search understands names, descriptions, tags and even the example code — no need to remember where a scenario lives. Clear the field to return to the showcase.

![Find the example you need with live search](code-examples-library--04-examples-search-live-filter.png)

## Step 5. Review the example in the detailed preview

Click an example card: the right panel shows its description, tags, the «Inputs» section with the parameters the node will accept, and the full syntax-highlighted code — so you can calmly read what the example does before inserting it. For instance, «HTTP GET and JSON parsing» queries an external API through the platform http namespace with SSRF protection.

![Review the example in the detailed preview](code-examples-library--05-example-detail-with-code-preview.png)

## Step 6. Code inserted at the cursor position

The example is inserted exactly where the cursor was — your surrounding code is preserved, and the example inputs are automatically added to the node schema (the «Schema» tab). From here the example can be edited like any regular code: platform method completion and args/state typing work immediately, no restart needed. The «Validate» button in the toolbar checks the result on a live runner.

![Code inserted at the cursor position](code-examples-library--06-example-inserted-at-cursor.png)

## Step 7. The editor suggests platform methods right inside the inserted example

**Result demonstration.** Completion works immediately after insertion, with no restart needed: type a platform namespace with a dot — for example files. — and the editor lists available methods with short hints, like a regular IDE. Suggestions cover all platform namespaces (files, http, tables, crm, wiki and more) plus your node's typed args/state.

**Summary.** You can insert a ready-made example and verify available platform methods directly in the editor.

![The editor suggests platform methods right inside the inserted example](code-examples-library--07-example-completion-in-action.png)
