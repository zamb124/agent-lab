# Working offline: outbox and exactly-once delivery

**Purpose:** keep working in a far corner or inside metal racking where connectivity drops.

**Problems solved:** without connectivity postings queue in the terminal outbox — work never stops; when the network returns documents arrive exactly once — no duplicates in stock.

**Result:** all offline actions reached the server, stock is correct.

## Step 1. Choose receiving

Scan the product and start receiving while the terminal is connected.

![Choose receiving](stock-tsd-offline-outbox--01-offline-receive.png)

## Step 2. Enter the quantity

Scan the bin and enter nine units.

![Enter the quantity](stock-tsd-offline-outbox--02-offline-quantity.png)

## Step 3. Offline commit queued in the outbox

Connectivity dropped between entry and posting — the terminal neither hung nor lost work: the document sits in the outbox with a ready idempotency key, the banner shows «pending: 1».

![Offline commit queued in the outbox](stock-tsd-offline-outbox--03-tsd-offline-enqueued.png)

## Step 4. Back online — the document shipped exactly once

**Result demonstration.** The outbox is empty, the bin holds exactly 9 — no re-delivery: the key written before the first attempt prevented a duplicate.

**Summary.** Offline is not a stop sign: keep scanning, the terminal ships it itself.

![Back online — the document shipped exactly once](stock-tsd-offline-outbox--04-tsd-offline-drained.png)
