Use the A2A API to send a message to a published workflow and read the resulting task. For a long run, subscribe to events or look up the task later.

## Send your first message

1. Create an API key in the console with `agents:read`. Copy the secret when it appears and store it on your server. Keep it out of client code, screenshots and logs.
2. Set `PLATFORM_TOKEN` and `FLOW_ID` in your server environment. Use the ID of a published workflow.
3. Read the Agent Card to check its skills, supported capabilities, branches and variables.

```bash
endpoint="https://linnex.io/flows/api/v1/${FLOW_ID}"
curl -fsS "$endpoint" -H "Authorization: Bearer ${PLATFORM_TOKEN}"
```

Send a JSON-RPC request to the same endpoint. Give every new message a distinct ID.

```bash
curl -fsS "$endpoint" \
  -H "Authorization: Bearer ${PLATFORM_TOKEN}" \
  -H 'Content-Type: application/json' \
  -d '{
    "jsonrpc": "2.0",
    "id": "request-1",
    "method": "SendMessage",
    "params": {
      "message": {
        "messageId": "msg-1",
        "role": "ROLE_USER",
        "parts": [{"text": "How do I return my order?"}]
      }
    }
  }'
```

## Follow a conversation

Keep the task ID and the context ID from the result. Use the context ID for the next user message in that conversation. When a task is waiting for input, send its task ID as well. Keep IDs separate for each end user.

| Goal | Method |
| --- | --- |
| Receive updates as they arrive | `SendStreamingMessage` |
| Return early and poll later | Set `params.configuration.returnImmediately` to true and call `GetTask` |
| Follow an existing task | `SubscribeToTask` |
| Request cancellation | `CancelTask` |

Check both the HTTP status and the JSON-RPC `error` field. If a connection drops during a run, check the known task before sending the same request again.

## Choose a branch and supply data

The default branch is `default`. Select another with `params.metadata.branch`. Pass declared variables in `params.metadata.variables`. Read the schema at `GET /flows/api/v1/{flow_id}/schema` before preparing values. Use `agents:write` only for integrations that need to change branches.

For file input use the supported file parts. For forms and interactive responses, see [Flow UI over A2A](flow-ui-protocol.md). It includes examples of a form submission, state changes and clients for JavaScript and Python.
