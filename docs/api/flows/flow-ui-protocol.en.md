---
title: Flow UI over A2A
description: Load the interface, display state changes and send user actions as A2A messages.
---

First fetch a `FlowUIDocument` to get the pages and blocks. During a run, read the task artifacts to update the screen. Send an A2A message when the user responds.

## Read task artifacts

The `state` artifact starts with a snapshot (`application/json`). Subsequent parts apply changes to that snapshot. The server includes paths used by templates, input fields, visibility conditions and HTML bindings. Text parts with the same artifact name form a continuous stream.

In this example the total changes from 1200 to 1500. A `render` event replaces a slot’s contents or appends a card to the conversation. A `navigate` event changes the current page. Treat an unknown event kind or data media type as a protocol error. The sample strings match the Russian test fixtures.

```json title="tests/fixtures/flow_ui/ui_artifacts.json#parts"
[
  {"data": {"email": "a@b.c", "total": 1200}, "mediaType": "application/json"},
  {"data": [{"op": "replace", "path": "/total", "value": 1500}], "mediaType": "application/json-patch+json"},
  {"data": {"kind": "render", "slot_id": "result", "blocks": [{"block_id": "summary", "type": "text", "markdown": "Заявка **{email}** принята"}]}, "mediaType": "application/vnd.platform.ui+json"},
  {"data": {"kind": "navigate", "page_id": "done"}, "mediaType": "application/vnd.platform.ui+json"},
  {"text": "Готово"}
]
```

Apply `application/json-patch+json` operations in order. The supported operations are `add`, `replace` and `remove`. In JSON Pointer segments, escape a slash as `~1` and a tilde as `~0`.

```json title="tests/fixtures/flow_ui/state_patch.json#cases[0].operations"
[
  {"op": "replace", "path": "/status", "value": "sent"},
  {"op": "remove", "path": "/customer/phone"},
  {"op": "add", "path": "/customer/email", "value": "a@b.c"},
  {"op": "replace", "path": "/items", "value": [1, 2, 3]}
]
```

## Send a user action

Set the message role to `ROLE_USER`. Include the `contextId` and, when resuming a task, its `taskId`. A chat turn contains text and optional file parts. For a form action send exactly one `application/vnd.platform.ui-action+json` data part.

Use the block’s action name and its `block_id` as the source. Map each input to its field path.

```json title="tests/fixtures/flow_ui/ui_action_message.json#part"
{
  "data": {
    "action": "submit",
    "source": "send_button",
    "fields": {"email": "a@b.c", "agree": true},
    "payload": {"plan": "pro"}
  },
  "mediaType": "application/vnd.platform.ui-action+json"
}
```

The server checks required fields, patterns and choices against the document. It writes the values to the supplied field paths and stores this action in `state.ui_action`.

```json title="tests/fixtures/flow_ui/ui_action_message.json#state_action"
{"name": "submit", "source": "send_button", "payload": {"plan": "pro"}}
```

## Get the document

| Request | Result |
| --- | --- |
| `GET /flows/api/v1/{flow_id}/interface?branch_id=default` | Page definitions, viewer permissions and supported actions |
| `GET /flows/api/v1/flow-ui/schema` | JSON Schema for the document, including `x-flow-ui-frozen-state-fields` |
| `GET /flows/api/v1/flow-ui/templates` | A page of starter templates |

Send JSON-RPC requests to `POST /flows/api/v1/{flow_id}`. Use `metadata.branch` to pick a branch and `metadata.variables` to pass run variables. See the [Flows A2A guide](index.md).

## Build a page

The starting page must match a page ID. Give each block a unique ID. Use sections, columns and tabs for layout, input blocks for fields and action blocks to submit. An agent can update a slot using `ui_render(slot_id, blocks)`, change pages with `ui_navigate(page_id)` or set a value with `state_set(path, value)`.

```json title="tests/fixtures/flow_ui/ui_artifacts.json#document"
{
  "start_page_id": "main",
  "pages": [
    {
      "page_id": "main",
      "title": "Заявка",
      "blocks": [
        {"block_id": "title", "type": "heading", "text": "Заявка {?customer.name}", "level": 2},
        {"block_id": "email", "type": "text_input", "field": "email", "label": "Email", "required": true},
        {"block_id": "send_button", "type": "button", "label": "Отправить", "action": {"name": "submit", "payload": {"plan": "pro"}}},
        {"block_id": "result", "type": "slot", "title": "Результат"}
      ]
    },
    {"page_id": "done", "title": "Готово", "blocks": [{"block_id": "done_text", "type": "text", "markdown": "Спасибо, {email}"}]}
  ]
}
```

## Bind text and visibility

Use `visible_when: {path, equals}` for an exact match. Without `equals`, null, false, zero, empty strings and empty arrays hide the block.

Insert a value with `{customer.name}`. A missing required value delays rendering. Use `{?path}` for an optional value or `{path|fallback}` for missing or empty text. Escape a literal opening brace with `\{`. Objects and arrays render as JSON.

```json title="tests/fixtures/flow_ui/templating.json#cases[0]"
{"name": "nested_path", "template": "Привет, {customer.name}!", "state": {"customer": {"name": "Анна"}}, "paths": ["customer.name"], "text": "Привет, Анна!"}
```

## Embed HTML

The HTML block runs in an isolated iframe with `sandbox="allow-scripts"`. It receives only the paths named in `fields`, `data-bind` and `data-show`. Include any paths that scripts read directly. The frame applies this content policy.

```text
default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: https:; font-src data: https:; media-src https:
```

Read values from `window.flowUi.state`. Use `onChange(callback)` to subscribe and call the returned function to unsubscribe. Use `send(action, payload)` to submit, `setValue(value)` to set a field locally, `resize()` to recalculate automatic height and `openUrl(url)` to open an HTTP or HTTPS link.

```json title="tests/fixtures/flow_ui/html_sandbox.json#bound_paths_cases[0]"
{"name": "bind_and_show_in_order", "source": "<section data-show=\"order\"><b data-bind=\"order.total\"></b><i data-bind='customer.name'></i></section>", "paths": ["order", "order.total", "customer.name"]}
```

## Client examples

```javascript
import { FlowUIClient } from '/static/core/lib/flow-ui/runtime/flow-ui-client.js';

const client = new FlowUIClient({ baseUrl: 'https://acme.linnex.io/flows', flowId: 'lead_form' });
client.on('state', (state) => console.log(state.total));
client.on('ui', (event) => console.log(event.kind));
await client.open();
await client.send({ action: { action: 'submit', source: 'send_button', fields: { email: 'a@b.c' }, payload: {} } });
```

```python
from core.clients.flow_ui_client import FlowUIClient
from core.ui_document.protocol import FlowUIActionMessage

client = FlowUIClient("https://acme.linnex.io/flows", flow_id="lead_form")
interface = await client.open()
result = await client.send(action=FlowUIActionMessage(action="submit", source="send_button", fields={"email": "a@b.c"}))
print(client.state["total"], [event.kind for event in client.events()])
```
