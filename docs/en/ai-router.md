---
title: "Linnex AI Router"
description: "Choose a project model, issue a BYOK or Managed key and check access before sending a paid request."
---

<p class="docs-lead">Connect a model to your application. Check access without generating tokens, then send one message.</p>

<div class="docs-api-strip">
  <div><span>Your provider key</span><strong>BYOK</strong><p>Linnex proxying is free. You pay the model provider directly.</p></div>
  <div><span>Company balance</span><strong>Managed</strong><p>Linnex charges your company’s plan. Set a daily spending limit in rubles.</p></div>
</div>

## 1. Choose a model and method

As a company admin, open [Linnex AI Router](/ai-router/catalog). Under **Project models**, set **Payment** to **BYOK · Your key** or **Managed · Company balance**. Search by connection name, provider ID or project. For this guide, select **chat/completions** next to the model.

The same model ID can appear more than once. Check the project, provider and method on the same row. For BYOK, select a connection to open its details. You can also search by connection ID.

Combine search terms. For example, `support BYOK chat` finds chat methods with `support` in the project or model name. Try `RAG` for embeddings or `TTS` for speech synthesis.

**Using your own server?** Open [AI providers](/ai-router/providers) → **Add provider**. Enter the compatible API address, provider key, tasks and upstream model IDs. Ask the platform administrator to enable a route for your project. Return to the catalog and select **Refresh**. The public ID can differ from the upstream model name.

Select a saved connection name to open its own page. Share that link with a teammate who administers the same company. Keep the provider key private.

### Route requests through a proxy

Open [AI providers](/ai-router/providers) → **Request routing**.

1. Find a provider by name or ID. On desktop, the list shows each current route. Use the arrow keys and Enter to select a provider. On mobile, tap **Provider** and start typing the name.
2. Select a route. The checkmark stays on the current route while the change is pending.
3. Wait for **Saved**. The rule applies to new BYOK and Managed requests for your company. Keep your existing keys.

| Route | How Router connects |
|---|---|
| Direct only | Connect directly without a proxy |
| Direct → proxy | Try a direct connection first, then an approved proxy if the connection fails |
| Proxy → direct | Try an approved proxy first, then a direct connection if the connection fails |
| Proxy only | Use the shared proxy pool without a direct connection |

**When can Router switch paths?** For generation, Router must establish that it has not sent the request. Authentication failures, refusals and rate limits do not trigger a switch. An empty proxy pool stops requests that require a proxy first.

**Why is an option locked?** System or deployment policy disallows this path. Project and destination restrictions can narrow your options further. Click **Restore** to inherit the default again. To pause requests to a provider, click **Block requests** and confirm.

**Default** follows the parent policy. **Custom** pins your choice even when it matches the current default. If a parent policy later disallows the route, Router stops sending requests until you select a permitted route or restore the default.

In SYSTEM, built-in provider settings apply to all companies. Custom connections belong only to the company that created them. The Router deployment must permit a route for each new connection.

### One version with several providers

When a model shows a **version and a numbered list**, use a single model ID in your application. The route administrator sets the order. Router chooses the first available provider before sending your message. Search by version or any listed provider. In the BYOK catalog, each provider links to its connection settings.

| Situation | What happens |
|---|---|
| The first connection is disabled before your call | An existing key can use the second connection for the same version and payment mode |
| One provider's route revision changes or its verification expires | Router skips that provider. If no eligible connection remains, the model disappears from the key's list and the request fails before dispatch |
| The first provider returns 429 | Router will not send your message to the second provider on this list. Switching models requires an [explicit fallback](#set-a-fallback-model) |
| The list or order changes | Existing keys gain no new permissions. Review the terms, issue a new key and replace it in your app |
| You need function calls | Choose a version with the `function_chat_v1` profile |
| You want to analyze a photo | Choose a BYOK version with the `vision_chat_v1` profile |
| You need uploaded files or structured JSON | Use an individual connection with the required support |

Check `GET /v1/models` without generating output. For `route_profile: "text_chat_v1"`, send `messages` with a `role` (`system`, `user`, `assistant`) and a `content` string. See `supported_parameters` for optional settings. A `400 unsupported_route_profile` error means no message was sent to a provider.

**How to call a function**

1. Check for `route_profile: "function_chat_v1"` and `supports_tools: true` in `GET /v1/models`. Each fallback model must have the same profile.
2. Send 1 to 128 uniquely named functions in `tools`, for example `[{"type":"function","function":{"name":"lookup"}}]`. Set `tool_choice` to `auto`, `required`, `none` or a declared function such as `{"type":"function","function":{"name":"lookup"}}`. To disable parallel calls, set `parallel_tool_calls: false`.
3. The model requests a function via `tool_calls`. When streaming, assemble fragments by call index first. Your application validates the arguments and runs the function. Router checks the message structure and matches results to calls. Your application handles validation against your JSON Schema.
4. Include the `assistant` message with its calls in the next request. Append one `tool` message per call with a `content` string and matching `tool_call_id`. Results can arrive in any order and must precede the next turn. Omit provider-specific metadata.

**How to attach an image**

For `vision_chat_v1`, send text or an array of parts in the `user` message’s `content`. Embed the image directly. Router does not fetch files from links. Replace `BASE64` with the Base64-encoded PNG data.

```json
[
  {"type": "text", "text": "What labels are visible on the chart?"},
  {"type": "image_url", "image_url": {"url": "data:image/png;base64,BASE64", "detail": "low"}}
]
```

Use parts for requests with images. Send up to four PNG, JPEG or WebP images totaling at most 4 MiB before encoding, with up to 16,777,216 pixels per image. The `detail` options are `auto`, `low` and `high`. The output is text. This profile does not combine images with function calls. All fallback models for an image request need the same profile.

## 2. Issue an application key

Starting from [application keys](/ai-router/keys)? Choose a billing mode and project. Under **Model access**, search for a model or provider and select each method you need. For example, select `chat/completions` for one model and `embeddings` for another. The key gets exactly those two permissions.

Select **Selected** to review the entire selection, including rows hidden by search. Changing the project or billing mode clears permissions and the spending limit. If the catalog is empty, open **All connections** and check the route. You must choose a method to issue a key.

All keys in a project share its daily limit. BYOK shows remaining requests. Managed shows available funds and active holds. A model’s hold applies to one request. For prices in USD, the RUB amount depends on the exchange rate and company plan at request time. Previewing access and issuing a key are free.

If terms change, review the affected connections. Select each method again or choose **Remove changed methods**. Other selections stay intact. You can issue a key with an exhausted project quota. Requests will fail until the limit resets or an administrator increases it.

Name the key and review the project, model, method and expiry. Confirm creation. The secret is shown once. Save it in your application’s secret store before leaving this view. If you lose the secret, revoke the key and issue a new one.

If the connection drops, retry from the same form without changing the fields. If you see **Key already issued**, check the name and prefix. A retry cannot create a second key or reveal the secret again.

Set two environment variables on your application server.

- `ROUTER_BASE_URL` — your deployment’s Router address ending in `/v1` without a trailing slash. Ask your platform administrator for this address.
- `ROUTER_API_KEY` — the application secret starting with `lnxr_`. Keep the upstream key in provider settings.

### Replace a secret without interrupting your application

1. Open [application keys](/ai-router/keys) and select **Manage** for the key. Choose **1 hour** or **24 hours** and confirm. The overlap ends earlier if the key expires.
2. Save the new secret now and deploy it to your applications. The key ID, permissions, limit and recorded usage stay the same.
3. Check access with `GET /v1/models`. This does not run a model. After the first production requests, refresh the page to compare the last use times for both secrets.
4. When all applications have switched, select **Disable old secret**. Otherwise the old secret stops working automatically at the deadline.

**If a secret leaks**, select **Disable immediately**. Confirming invalidates all previous secrets for this key. If you lose the response, refresh the list and check the history under **Manage**. You cannot view a secret twice. If the replacement succeeded but you have no secret, replace it immediately and update your applications.

### Grant a subset of permissions to another application

Under **Manage**, select **Copy rules**. Enter a new name and choose the model and method pairs you need from the current catalog. The project, billing mode, key limit and exact expiration date stay the same. The new key has its own secret and usage. Both keys share the project’s daily limit. For the same application, use secret replacement instead.

### How to stop requests temporarily

Open [Application keys](/ai-router/keys) and choose **Pause** in the key’s row. Once the status reads **Paused**, the key cannot start requests or list models. Requests already accepted can still complete and incur charges.

Choose **Resume** to use the same key again. Its expiration date, allowed methods and accumulated spend stay the same. If another administrator changed its status, check the refreshed row. If you lost the key, choose **Revoke** and issue a new one. Revocation is permanent.

<a id="router-check-access"></a>

## 3. Check access without generation

Choose cURL or the OpenAI SDK. Install `openai` with pip for Python or npm for Node.js. Save the Node.js example as a `.mjs` file.

<!-- router-models-examples -->

In the `data` array, find `id` for your model. An empty list means this key currently has no available models. Check the project, billing mode and route grants.

## 4. Send a message

Replace `MODEL_ID` with the exact ID from the response. This call may incur charges.

```bash
curl --include --fail-with-body "$ROUTER_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $ROUTER_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Accept-Language: en" \
  -d '{
    "model": "MODEL_ID",
    "messages": [{"role": "user", "content": "Reply with Hello"}]
  }'
```

Read the generated text in `choices[0].message.content`. Check model counters under `usage`.

## Choose a model by task and context window

In the [console](/ai-router/catalog), open **Project models** and select **Model task**. On mobile, the task selector is below the search box. Choose a method in the model row to create a key for that method. Check `allowed_methods` and `capabilities` in `GET /v1/models` for the permissions of that specific key.

**For a long conversation**, set **Min. context (tokens)**. Only methods with a known window at least that large will appear. Choose **Any** to include models whose context window is unknown.

One model ID can use different connections for different methods. The console shows each known limit next to its method. The model list and detail APIs include `context_length` only if every method available to your key has the same known window. The provider may limit the reply to fewer tokens.

## Images, speech and search

<div class="docs-api-strip">
  <div><span>Generate an image from text</span><strong><code>images/generations</code></strong><span>image_gen</span></div>
  <div><span>Edit a photo</span><strong><code>images/edits</code></strong><span>image_edit</span></div>
  <div><span>Transcribe audio</span><strong><code>audio/transcriptions</code></strong><span>voice_stt</span></div>
  <div><span>Read text aloud</span><strong><code>audio/speech</code></strong><span>voice_tts</span></div>
  <div><span>Embed text</span><strong><code>embeddings</code></strong><span>embedding</span></div>
  <div><span>Rank search results</span><strong><code>rerank</code></strong><span>rerank</span></div>
</div>

To describe a photograph in words, choose a chat model that accepts image input. Chat access alone does not guarantee vision support. Video generation is currently unavailable through the public API.

### Generate an image

Choose a model with `image_gen` and replace `MODEL_ID` with its public ID. Managed generation via OpenRouter requires a model that accepts a prompt without a source file. If the model is missing, check project and key access to `images/generations`.

These calls may incur charges. With BYOK, your provider bills you for the model.

```bash
curl --fail-with-body "$ROUTER_BASE_URL/images/generations" \
  -H "Authorization: Bearer $ROUTER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"MODEL_ID","prompt":"A lighthouse at sunrise","n":1}'
```

For OpenRouter models, inspect `image_parameters` in `GET /v1/models`. Choose from `values` or stay within `min` and `max`. Exact pixel dimensions require support for `size`. Use it separately from `resolution` and `aspect_ratio`. Start with one image and no optional parameters. An `unsupported_image_parameter` error means the request has not reached the provider.

OpenRouter treats `n` as an upper bound. Save all items in `data` even when fewer images arrive.

Check `data[0].url` or `data[0].b64_json`. Fetch the HTTPS file or decode the Base64 data. For Managed generation via OpenRouter, `usage.cost` can arrive without token counts. If the provider omits the price, wait for reconciliation in **Requests**. Repeating the request may generate and bill another image.

### Edit an image

The key needs separate `images/edits` access. Choose image editing to work with source files. Replace `photo.png` with your file path.

For OpenRouter, check `image_edit_parameters.image` on the model. Router checks each source image before forwarding the request.

| Field | What to check |
|---|---|
| `min` and `max` | The file count must fall within this range, inclusive. |
| `min_edge` | Both width and height of each image must reach this minimum in pixels. |
| `max_pixels` | Multiply each image’s width by its height. The product must stay at or below this limit. |

For example, with `min_edge = 256` and `max_pixels = 16777216`, a 4096 × 4096 image fits. A 200 × 1600 image is too narrow. For `image_edge_too_short`, check the shortest edge across all files. For `image_pixel_limit_exceeded`, reduce the resolution of the largest image. Dimension limits appear when the provider reports them. Send files without a mask or `input_fidelity`. For masking, use a compatible BYOK connection.

```bash
curl --fail-with-body "$ROUTER_BASE_URL/images/edits" \
  -H "Authorization: Bearer $ROUTER_API_KEY" \
  -F 'model=MODEL_ID' -F 'image=@photo.png;type=image/png' \
  -F 'prompt=Replace the sky with a clear blue sky'
```

Use `image` for a single file or repeat `image[]` up to 16 times. The gateway accepts PNG, JPEG and WebP. An optional PNG `mask` applies to the first image. The full form is limited to 8 MiB. Providers may impose stricter limits.

<a id="router-fallback"></a>

## Set a fallback model

By default Router calls only the requested model. If it refuses, your application gets an error. To allow a switch for **one request**, include `fallback_models` in `POST /v1/chat/completions` or `POST /v1/responses`. With the OpenAI Python SDK, pass the field in `extra_body`.

```json
{
  "model": "MODEL_ID",
  "fallback_models": [
    "SECOND_ID",
    "THIRD_ID"
  ],
  "messages": [
    {
      "role": "user",
      "content": "Hello!"
    }
  ]
}
```

1. Use IDs from `GET /v1/models` with the same key. Check that each model supports your method and inputs. Each provider may receive the full request.
2. List up to three alternatives in priority order. Omit duplicates and the primary ID. An empty list disables switching. If any ID is unavailable to your key or disabled in the catalog, Router stops before sending the request to the primary model.
3. Check **`model`** in the response. With a nonempty list, **`X-Linnex-Fallbacks`** counts switches on success. Zero means the primary model answered.

Router advances only after a confirmed provider rate limit or model-not-found error. A provider retry veto, access failure, insufficient funds, timeout or interrupted stream stops the call. Router never combines partial answers.

**What does it cost?** Billing mode stays fixed. Managed requires the same pricing basis across the list. Router releases the rejected hold and checks the current budget at the original rates. A changed connection or price ceiling stops the request. BYOK proxying stays free. Each admitted attempt counts toward the request limit. Search for the same `X-Request-ID` to see all attempts in project history.

## Costs and caching

Under **Projects**, BYOK counts admitted requests even if a provider fails. Managed shows charges and holds separately. A hold reduces the available amount until settlement.

**If a key has been revoked**, a company administrator can open [Keys](/ai-router/keys) → **Revoked keys**. Identify the key by name, project and ID. **Change history** shows who revoked it and when. **Requests** lists past operations. You cannot reactivate the key or view its secret.

<a id="router-find-charge"></a>

### Find a charge

1. Under [application keys](/ai-router/keys), select **Requests** next to the key to see its latest 20 operations. For all keys, select **Requests** on the [project](/ai-router/projects) row. Use **Older** and **Newer** to browse the history.
2. To find a specific request, paste the `X-Request-ID` response header value and select **Find**. Search stays scoped to the chosen key or project. Requests rejected before Billing admission may have no operation.
3. Compare the hold with the charge. A dash means data is unavailable. Wait for requests in review to settle before retrying. Check BYOK model charges with your provider.

Use the copy button next to `X-Request-ID`. Even on a fallback attempt, it copies the ID of the whole request so you can find all its attempts in the project.

For versions with several providers, history shows the selected provider and its position at admission. Position 2 means the first connection was unavailable before dispatch. The position does not count attempts. Check the operation status and charge to confirm the outcome.

For internal Router calls, speech, embedding and reranking quantities appear once confirmed. With BYOK, the provider applies its own billing rules.

<div class="docs-api-strip">
  <div><strong>Speech characters</strong><span>Number of characters sent to the speech synthesis model.</span></div>
  <div><strong>Audio, sec</strong><span>Each chunk rounds up separately. Two chunks lasting 1.2 and 2.1 seconds appear as 2 and 3 seconds on their receipts.</span></div>
  <div><strong>Input tokens</strong><span>Embeddings count the input texts. Reranking also counts the query.</span></div>
  <div><strong>Of which reasoning</strong><span>Included in output tokens. If 12 of 30 tokens went to reasoning, the total remains 30.</span></div>
  <div><strong>Search units</strong><span>Search usage confirmed by the provider. Zero means no search was used.</span></div>
  <div><strong>Amount confirmed after reconciliation</strong><span>The same operation now has a final charge based on updated evidence. No additional payment is needed.</span></div>
</div>

The reasoning and search rows appear only when the provider reports those counters.

### Verify a Managed charge

Expand **How the charge was calculated** for a settled request. A change of plan leaves the original rates intact.

**Cost in USD.** Multiply the provider amount by the Central Bank of Russia rate per dollar and your plan multiplier. The provider has already applied any cache discounts.

> For example, 0.05 USD × 80 RUB per dollar × 1.25 = **5 RUB**.

**Per-unit rates.** Multiply the confirmed quantity by the unit price. For example, 4 × 0.25 RUB = **1 RUB**.

**Per-token rates.** Each line shows quantity, rate and subtotal. Add input, cache reads, cache writes and output. Writes with different lifetimes appear on separate lines.

The breakdown appears only when the amounts can be verified. With **BYOK**, the proxy is free. Check your provider’s dashboard for model charges.

### Read the cache counters

Place stable instructions and tool definitions first and the user question last. Cache support depends on the model and method.

- **Read** counts reused tokens. If the model provides details, look for `cached_tokens` in `usage.prompt_tokens_details`.
- **Write** counts new tokens stored in the cache. Writes can cost more than regular input. When the provider reports cache lifetimes, the breakdown appears below the total. These tokens are already included in writes.
- **Uncached input** excludes both reads and writes. For example, 200 input tokens with 100 reads and 15 writes leave 85 uncached tokens. This line is hidden if either count is missing.

**Input served from cache** shows how much input the provider reused. Reading 100 of 200 input tokens from cache gives 50%. The amount saved depends on rates and write costs. The share is hidden when the counts are incomplete.

If two requests have the same prefix but cache reads are zero, check the model documentation for minimum length, expiry and explicit cache markers. Token counts alone cannot tell you the discount.

Select **View all attempts** on a fallback row to see the whole request without copying its ID.

For a confirmed Managed charge, compare the total with the cost of the same tokens **without caching** at the original rates. Writes may add a premium, while reads may save money. The total already includes the difference. Router hides this comparison when it cannot calculate it exactly.

## Change the model in chat or Flows

Select the model next to the message box. Search by provider, model ID or a combination of words. Select **Available** to keep only the models you can use now.

| What you see | What to do |
|---|---|
| **All** has matches and **Available** shows 0 | Select **Show why**. The search stays in place and each locked model shows the reason below its name. |
| **No models found** | Shorten the query or use the clear button in the search box. Your model selection stays the same. |
| A lock and a connection name | Use the settings button beside the model. If the results point to a single connection, use the link below the list. |

Choose who picks the model for a text chat.

- **Agent settings** lets the agent choose a model for each step. Your company may have configured a paid model.
- **Auto · Free** limits steps that allow a chat selection to free models. If none qualify, the step stops without a paid request.
- **A specific model** pins the provider and model. If it becomes unavailable, the chat keeps your choice and draft.

In Flows, open the model settings for a text chat node and select **Linnex LLMs → Auto · Free**. This pins the node to free models regardless of the chat selection. Only specific models from the free pool can serve as fallbacks. Other steps keep their own pricing.

### Who pays for a Flows request?

Check the label under the model before saving. If your team already uses its own key with a built-in provider, keep inheritance and check the [task settings](/ai-router/providers?capability=llm_chat). Pinning that provider manually selects Managed.

| Node selection | What happens |
|---|---|
| Use step settings | An allowed chat choice takes precedence over company and platform settings. If the chosen connection fails, the source stays fixed. |
| Custom server · BYOK | The request uses this connection. You pay the provider directly. The Linnex proxy is free. |
| Built-in provider · Managed | Charges go to the project balance. |
| Linnex LLMs · Free | Only verified free models are eligible for this step. |

**Two custom connections.** Pin the primary server and add the second as a fallback. Choose a Chat model on each connection. Router rejects connections that require additional HTTP headers or request body defaults. Set generation parameters on each call. The fallback does not inherit provider-specific fields from the primary server.

Set the API key, server URL and folder on the connection. To switch models on failure, add an explicit fallback with the same payer. If a lock appears beside a fallback, change or remove it. With no fallback, an error ends the step.

**If your selection cannot be restored**, choose again. An old `linnex_llm/auto` record or an incomplete provider and model pair cannot select a model. Choose **Use step settings** in Flows to inherit the configured model, or **Auto · Free** to require a free model. For the public API, use an ID from `GET /v1/models`.

**Using Linnex Desktop in your IDE?** Check the model selector. If the saved model is marked **Недоступна** (unavailable), the agent keeps your choice and blocks sending. Pick an available model or **Модель компании по умолчанию** (company default). After an administrator restores the connection, start a new session to reload the catalog.

### Restore access to your selected model

In **chat**, select the name with the lock icon. The top of the list shows the reason and a **Manage connection** link. To check another model, search for it and select the gear next to its name.

In **Flows**, open **Provider** and type a name. Under **Unavailable**, select the gear next to the connection, or press Tab to focus it and Enter to open it. Searching and opening settings preserve the node’s selection.

1. **Open the connection.** For the current provider, you can also use the link below the node fields. Without a selected provider, **Manage providers** opens [task settings](/ai-router/providers?capability=llm_chat).
2. **Check the company and payer.** A built-in provider opens the task form. A custom server opens its connection card. If you need an administrator, use **Copy link** and share the address. The link contains no API key.
3. **Save and return.** Saving changes the company setting. Switch back to the original tab. The catalog refreshes and your draft stays in place. Choose an available model explicitly.

If an administrator rotates the key between selection and dispatch, Router may reject the attempt with HTTP 403. Check access, reopen the catalog and start a new turn. Router will not substitute another key.

- **Provider not connected** — choose another connection or contact your administrator.
- **No models for this task** — check whether the connection supports the node’s task.
- **Model disabled** or **Temporarily unavailable** — choose a different model. If the locked model is still selected in chat, your draft stays in the message box while you switch.

If a pinned model disappears, sending stops until you select another model or **Agent settings**. The developer sets fallback models in the node editor. Without them, a refusal fails the step. Company defaults never add backups to a node.

For a shared resource, leave both fields empty to inherit its selection or specify both provider and model. To change the provider or URL of a connection with its own key, select a separate resource. This keeps the key with its original connection.

For an application, check `GET /v1/models` with its own key. The key and the chat user can have different permissions.

## Troubleshooting

`llm_proxy_invalid_request` · Flows and OnlyOffice

The Flows adapter accepts a subset of OpenAI fields. For example, sending `provider`, `models`, `plugins` or `fallback_models` in a request returns HTTP 400 before dispatch. To use a fallback, configure the Flows node or use an application key with the [public Router API](#router-fallback). Keep your routing constraints intact when retrying.

`invalid_api_key`

Check expiry and the application secret. Revoke and replace a lost key.

`provider_access_denied`

Check the provider connection and model permissions.

`rate_limited`

Reduce request frequency and check project limits.

`operation_already_admitted` or `operation_conflict`

Check the original operation. Each idempotency key identifies one request. Use a fresh key only for a new action.

`outcome_unknown` or `upstream_outcome_unknown`

Save `x-request-id`. Confirm the outcome before retrying to avoid duplicate charges.
