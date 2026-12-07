# Shipping from the warehouse: zone scan and posting

**Purpose:** ship a picked document — register goods leaving the warehouse without paper marks.

**Problems solved:** scanning the shipping zone prepares the posting — shipping is one action; the terminal reconciles lines, no discrepancies.

**Result:** the document is shipped, warehouse stock reduced by fact.

## Step 1. Scan the shipping zone — the leg is ready

The «ship» flow never asks for lines: one dock/zone scan confirms the shipment — every open leg line posts in a single commit without re-scanning each product. The backend guards the privilege: ship commits only on legs explicitly marked scan_flow=ship.

![Scan the shipping zone — the leg is ready](stock-tsd-document-ship--01-tsd-ship-review.png)

## Step 2. Order shipped — both lines reconciled

**Result demonstration.** One dock scan closed the whole leg: coffee 5 → 1, tea 8 → 2 — both document lines posted and the order is done.

**Summary.** Shipping: scan the order → scan the dock → commit.

![Order shipped — both lines reconciled](stock-tsd-document-ship--02-tsd-ship-done.png)
