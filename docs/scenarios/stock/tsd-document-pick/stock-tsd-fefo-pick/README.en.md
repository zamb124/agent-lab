# FEFO picking: earliest expiry first

**Purpose:** pick perishables correctly — the earliest-expiring batch ships first.

**Problems solved:** the terminal itself leads to the batch with the nearest expiry — the operator does not mentally compare dates; exactly the early batch is written off, expired stock never piles up.

**Result:** the bin shows the correct batch written off, expiry rotation under control.

## Step 1. Start picking the order

Scan the order and open the picking task.

![Start picking the order](stock-tsd-fefo-pick--01-start-fefo.png)

## Step 2. The hint points to the earliest-expiry lot

The document line already reserved the earlier lot — the hint points to its bin. The operator does not compare label dates: the warehouse strategy made the choice.

![The hint points to the earliest-expiry lot](stock-tsd-fefo-pick--02-tsd-fefo-expected.png)

## Step 3. Confirm the lot

Compare the lot number on the package with the suggested lot and confirm it.

![Confirm the lot](stock-tsd-fefo-pick--03-confirm-lot.png)

## Step 4. Scan the bin — the earlier lot was taken

**Result demonstration.** Bin stock is «8»: of 10 units, 2 were taken exactly from the «best before +10 days» lot — checkable in «Lots» on the desktop where each lot shows its date.

**Summary.** On a FEFO warehouse the nearest-expiry lots leave first automatically — the operator just scans where the terminal leads.

![Scan the bin — the earlier lot was taken](stock-tsd-fefo-pick--04-tsd-fefo-bin-contents.png)
