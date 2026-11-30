# Full warehouse cycle: admin setup → operator shift on the handheld

**Purpose:** a single zero-to-result instruction — from warehouse registration to posted handheld operations.

**Problems solved:** shows the admin needs no programmer — every directory is filled through forms; the operator needs no desktop — all work is done by scans.

**Result:** a warehouse with topology, directories and rules; product received, moved, counted and shipped — all posted to the ledger.

## Step 1. Register the warehouse — topology builds itself

«Settings → Warehouses → Create»: code and name are all you type. The «standard» layout unfolds «Receiving / Stock / Packing / Shipping» zones and «incoming, outgoing, internal» operation types by itself.

![Register the warehouse — topology builds itself](stock-full-lifecycle--01-admin-warehouse-create.png)

## Step 2. Register the first product

«Products → Create» opens the catalog picker: if the product is already in the shared catalog, attach it in one row; otherwise «Create new». SKU, base UoM and a barcode are the minimum the handheld needs.

![Register the first product](stock-full-lifecycle--02-admin-product-in-table.png)

## Step 3. The map is ready: zone, bins and a pallet

**Result demonstration.** Under «Stock» in the tree — two rack bins and a pallet. Each has a barcode — time for putaway rules.

![The map is ready: zone, bins and a pallet](stock-full-lifecycle--03-admin-locations-ready.png)

## Step 4. Take the handheld and pick the warehouse

The handheld opens with the warehouse list — the operator picks theirs once per shift. It shows only what the admin registered through forms.

![Take the handheld and pick the warehouse](stock-full-lifecycle--04-tsd-warehouse-picked.png)

## Step 5. Receiving: product → bin → qty → slide

The receiving machine walks scan by scan: product barcode, destination bin barcode, quantity on the big keypad — then a left-to-right slide commits. The slide can't fire from an accidental glove touch.

![Receiving: product → bin → qty → slide](stock-full-lifecycle--05-tsd-receive-review.png)

## Step 6. Order scan — the document goes to work

The ERP order resolves into a document card: number and line count. «Start execution» opens a session — the backend picked the «pick» flow itself from the operation type.

![Order scan — the document goes to work](stock-full-lifecycle--06-tsd-document-card.png)

## Step 7. The shift ran the full cycle

**Result demonstration.** Two products received, a count posted, a bin-to-bin move, a two-line order pick and a pallet move — all with scans and slides, on entities the admin created through forms.

**Result demonstration.** The screen shows the completed action.

**Summary.** «Set up the warehouse → hand over the terminal → the warehouse runs» — registration to ledger with no code and no paper.

![The shift ran the full cycle](stock-full-lifecycle--07-tsd-shift-done.png)
