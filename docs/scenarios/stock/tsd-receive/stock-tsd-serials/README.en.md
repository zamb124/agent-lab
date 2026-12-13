# Receiving serialized devices: every number tracked

**Purpose:** receive serialized equipment — every device tracked individually, not just counted.

**Problems solved:** the terminal guides serial entry in sequence — first, then the rest; any device is found by its serial at any time — warranty and returns stop being a lottery.

**Result:** three devices with unique numbers received into the bin.

## Step 1. Start receiving the product

Scan a serialised product and select receiving.

![Start receiving the product](stock-tsd-serials--01-serial-start.png)

## Step 2. Enter the first device serial

For a serialized product the quantity step is a single serial field, no numpad: the system sets quantity 1 itself. The line is recorded right after confirming.

![Enter the first device serial](stock-tsd-serials--02-tsd-serial-entry.png)

## Step 3. Add the remaining serials

Each serial is its own execution line: after recording, scan the product and enter the next number. The lines list shows every SN before commit.

![Add the remaining serials](stock-tsd-serials--03-tsd-serial-lines.png)

## Step 4. Scan the bin — three devices on stock

**Result demonstration.** The bin shows stock «3» — three received devices, each under its own serial. The system recognises the exact unit on shipment and returns.

**Summary.** Serialized stock is received one scan per unit — no quantity field; a duplicate number is rejected.

![Scan the bin — three devices on stock](stock-tsd-serials--04-tsd-serial-bin-contents.png)
