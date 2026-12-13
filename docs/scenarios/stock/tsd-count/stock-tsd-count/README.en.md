# Bin counting on the handheld: fact vs records

**Purpose:** reconcile a bin's contents with the records — spot inventory without stopping the warehouse.

**Problems solved:** scanning the bin shows the expected contents — you count facts instead of guessing items; several products in a row post as a single document.

**Result:** discrepancies are posted in one go, stock matches reality.

## Step 1. Scan a bin — book contents

The bin card shows book stock: «Coffee» — 5, «Tea» — 8. «Count» starts a cycle count — the bin is already the source; just scan products one after another.

![Scan a bin — book contents](stock-tsd-count--01-tsd-count-sheet.png)

## Step 2. Enter the actual count

Scan the first product and enter the number of units in the bin.

![Enter the actual count](stock-tsd-count--02-first-count.png)

## Step 3. Count the second product

Scan the next product in the same bin and enter its quantity.

![Count the second product](stock-tsd-count--03-next-count.png)

## Step 4. Count products in a row — one commit

**Result demonstration.** Counting is a flow: scan product → counted quantity → next product. The bin stays between lines — no need to rescan it. Review shows both lines before commit.

**Summary.** Check each line’s quantity before confirming the count.

![Count products in a row — one commit](stock-tsd-count--04-tsd-count-review.png)
