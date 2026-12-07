# Bin counting on the handheld: fact vs records

**Purpose:** reconcile a bin's contents with the records — spot inventory without stopping the warehouse.

**Problems solved:** scanning the bin shows the expected contents — you count facts instead of guessing items; several products in a row post as a single document.

**Result:** discrepancies are posted in one go, stock matches reality.

## Step 1. Scan a bin — book contents

The bin card shows book stock: «Coffee» — 5, «Tea» — 8. «Count» starts a cycle count — the bin is already the source; just scan products one after another.

![Scan a bin — book contents](stock-tsd-count--01-tsd-count-sheet.png)

## Step 2. Count products in a row — one commit

Counting is a flow: scan product → counted quantity → next product. The bin stays between lines — no need to rescan it. Review shows both lines before commit.

![Count products in a row — one commit](stock-tsd-count--02-tsd-count-review.png)
