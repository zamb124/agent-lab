---
name: conversation-cards
description: Render a table, a chart or a form in a conversation when the user needs a visual result.
allowed-tools: ui_render
---

# Conversation cards

Use `ui_render` with `slot_id=conversation` for a visual summary of verified results.
Use only data and file identifiers returned by tools in this session. Confirm the user's access to each source.
Use a short text response for simple answers. A proposed editor change already owns its confirmation card.
Do not render an imitation of an approval button, receipt or pending action.
