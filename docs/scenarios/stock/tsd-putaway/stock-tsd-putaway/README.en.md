# Putaway after receiving: goods to their place

**Purpose:** move received goods from the receiving zone into storage bins — the final step of a delivery.

**Problems solved:** the destination bin is confirmed by scan — putting away to the wrong place is impossible; the terminal shows what awaits putaway, nothing is forgotten in receiving.

**Result:** goods stored in their bin and available for orders.

## Step 1. Start putaway

Scan the product and select putaway on the card.

![Start putaway](stock-tsd-putaway--01-putaway-product.png)

## Step 2. Scan the target bin

After scanning the source bin, scan the storage bin.

![Scan the target bin](stock-tsd-putaway--02-putaway-destination.png)

## Step 3. Putaway captured — destination bin scanned

The «putaway» flow follows the physics: pick the product from staging → confirm the pick point → arrive at the target bin (the screen hints «where to put it») → enter quantity. Source and destination are separate scans — direction can't flip.

![Putaway captured — destination bin scanned](stock-tsd-putaway--03-tsd-putaway-steps.png)

## Step 4. Scan the storage bin — the product is put away

**Result demonstration.** The bin card shows the stored coffee — putaway hit the movement log; staging is cleared.

**Summary.** Putaway against an order: scan document → product → staging → bin → qty → commit.

![Scan the storage bin — the product is put away](stock-tsd-putaway--04-tsd-putaway-done.png)
