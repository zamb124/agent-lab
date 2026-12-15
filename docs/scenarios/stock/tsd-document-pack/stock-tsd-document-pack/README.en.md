# Packing on the handheld: goods into a container

**Purpose:** pack picked goods into a box or pallet — so the load travels and is tracked as a single unit.

**Problems solved:** after scanning a product the terminal itself waits for the container — the order of actions cannot be mixed up; box contents are visible on scan at any time.

**Result:** goods packed into the container, the unit is ready for shipping.

## Step 1. Open the packing order

Scan the order and start packing from its card.

![Open the packing order](stock-tsd-document-pack--01-pack-order.png)

## Step 2. Scan the product — terminal awaits the box

The «pack» flow is strict: after the product the machine accepts a container only — a bin scan is rejected. The terminal cannot mix up a shelf and a box.

![Scan the product — terminal awaits the box](stock-tsd-document-pack--02-tsd-pack-product.png)

## Step 3. Check the quantity in the box

After scanning the box, enter three units and confirm packing.

![Check the quantity in the box](stock-tsd-document-pack--03-pack-confirm.png)

## Step 4. Scan the box — the product is inside

**Result demonstration.** The box card shows the packed coffee — packing hit the movement log; the quant sits on the container.

**Summary.** Packing against an order: scan document → product → box → qty → commit.

![Scan the box — the product is inside](stock-tsd-document-pack--04-tsd-pack-box.png)
