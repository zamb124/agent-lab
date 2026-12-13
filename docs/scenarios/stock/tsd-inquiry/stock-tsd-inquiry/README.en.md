# Scan inquiry: product, bin and equipment

**Purpose:** learn everything about any warehouse object with one scan — where the product is, what the bin holds, whose equipment it is.

**Problems solved:** scanning a product opens its card with per-bin stock; rescanning a bin switches the card to its contents — no menu diving; scanning a terminal assigns it to the shift right from the card.

**Result:** any 'what is this and where' question is answered by one scan.

## Step 1. Product scan — card with stock

Free inquiry: scanning a product with no active task opens its card — photo, barcode, per-bin stock (loading asynchronously) and «receive / move / count» actions.

![Product scan — card with stock](stock-tsd-inquiry--01-tsd-inquiry-product.png)

## Step 2. Scan a second product

Keep the card open. Scanning the tea replaces the coffee details with the tea details.

![Scan a second product](stock-tsd-inquiry--02-next-product.png)

## Step 3. Bin scan — the card switched to its contents

The same sheet in place became the bin card: book contents «Coffee 5 + Tea 8». No window stack growth — the operator scans in a row, the terminal follows.

![Bin scan — the card switched to its contents](stock-tsd-inquiry--03-tsd-inquiry-bin.png)

## Step 4. Equipment scan — bound to the shift from the card

**Result demonstration.** The cart barcode opened the resource card, «bind» claimed it for the operator on the server — the equipment chip now shows the cart code. No menus, no typing.

**Summary.** Any scan from any screen — the right card; a rescan refreshes it in place.

![Equipment scan — bound to the shift from the card](stock-tsd-inquiry--04-tsd-inquiry-resource.png)
