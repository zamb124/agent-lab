# Putaway after receiving: goods to their place

**Purpose:** move received goods from the receiving zone into storage bins — the final step of a delivery.

**Problems solved:** the destination bin is confirmed by scan — putting away to the wrong place is impossible; the terminal shows what awaits putaway, nothing is forgotten in receiving.

**Result:** goods stored in their bin and available for orders.

## Step 1. Putaway captured — destination bin scanned

The «putaway» flow follows the physics: pick the product from staging → confirm the pick point → arrive at the target bin (the screen hints «where to put it») → enter quantity. Source and destination are separate scans — direction can't flip.

![Putaway captured — destination bin scanned](stock-tsd-putaway--01-tsd-putaway-steps.png)

## Step 2. Scan the storage bin — the product is put away

**Result demonstration.** The bin card shows the stored coffee — putaway hit the ledger; staging is cleared.

**Summary.** Putaway against an order: scan document → product → staging → bin → qty → commit.

![Scan the storage bin — the product is put away](stock-tsd-putaway--02-tsd-putaway-done.png)
