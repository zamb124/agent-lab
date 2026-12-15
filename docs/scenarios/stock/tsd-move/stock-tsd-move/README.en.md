# Moving stock on the handheld: bin to bin

**Purpose:** move goods inside the warehouse — closer to the picking zone or up a tier — right from the handheld, no desktop needed.

**Problems solved:** scanning a product shows where it sits; the terminal walks through 'source → destination → quantity', so a move cannot go to the wrong bin.

**Result:** the product is registered in the new bin, stock visible on the terminal right after posting.

## Step 1. Scan a product — see where it sits

The product card answers «where to pick from» instantly: per-bin stock rows load asynchronously without blocking the scanner. «Move» starts a relocation — the product is already in the line.

![Scan a product — see where it sits](stock-tsd-move--01-tsd-move-card.png)

## Step 2. Scan the destination bin

After scanning the source bin, scan the barcode of the destination bin.

![Scan the destination bin](stock-tsd-move--02-move-destination.png)

## Step 3. Source → destination → quantity → commit

The move route is two bin scans and a digit: the terminal verifies both bins belong to the session warehouse and hold stock. The review line shows the «source → destination» route and quantity.

![Source → destination → quantity → commit](stock-tsd-move--03-tsd-move-review.png)

## Step 4. Scan the destination bin — stock is there

**Result demonstration.** Bin B shows both moved products with new quantities — the move hit the movement log, not just the screen.

**Summary.** Moving on the handheld: scan product → «Move» → source → destination → quantity → commit.

![Scan the destination bin — stock is there](stock-tsd-move--04-tsd-move-bin-b.png)
