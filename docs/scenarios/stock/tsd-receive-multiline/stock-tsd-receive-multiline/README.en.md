# Multi-line receiving: one posting for everything

**Purpose:** receive a multi-line delivery in sequence — no paperwork per line.

**Problems solved:** all received lines collect into one review screen — the whole volume is visible before posting; one posting for the entire delivery instead of a stack of documents.

**Result:** three items rest in one bin, stock updated in a single posting.

## Step 1. Three lines in review — one posting

After «5» for coffee the terminal waited for the next product. Tea scan → rescan the bin (where THIS product goes) → «7», cocoa scan → bin → «3»: three lines entered in a row. Posting goes as a single document.

![Three lines in review — one posting](stock-tsd-receive-multiline--01-tsd-receive-multiline-review.png)

## Step 2. Stock: three items on one bin

**Result demonstration.** The ledger confirms: coffee 5 + tea 7 + cocoa 3 sit on bin A — all posted by a single commit.

**Summary.** Batch receiving: product → bin → qty → next product → … → one commit.

![Stock: three items on one bin](stock-tsd-receive-multiline--02-tsd-receive-multiline-done.png)
