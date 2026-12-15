# Line problem: shortage reported right from execution

**Purpose:** the operator reached the assigned bin — the shelf is empty or goods are damaged. Execution shouldn't stop silently, the fact must be recorded honestly.

**Problems solved:** the problem button on the run screen opens a sheet: reason, shortage, photos. The backend shortens the line, releases the empty spot's reservation and schedules a recount — the movement log is fixed by inventory, not by «not found».

**Result:** shortage recorded, reserve freed, session closed — the queue gives the next work.

## Step 1. Problem sheet: reason, shortage and photo

The operator physically cannot fulfil the line — the goods are missing. The sheet asks the reason and how many are short; photos attach as escalation evidence.

![Problem sheet: reason, shortage and photo](stock-tsd-document-exception--01-tsd-exception-sheet.png)

## Step 2. Shortage recorded — line and reserve reconciled

**Result demonstration.** The line shortened 4 → 2, the bin reserve released — the «promise» on the empty spot is lifted, nobody else will be sent there. A recount task is set: inventory fixes the book quantity.

**Summary.** Problem: execution → button → reason + shortage → report.

![Shortage recorded — line and reserve reconciled](stock-tsd-document-exception--02-tsd-exception-done.png)

## Step 3. Recount task — counted fact

«Give me work» issued the suspect-bin recount task — it outranks the remaining pick. The operator walked to the spot, scanned the bin and the product, entered the counted 8: more than book — the delta goes to inventory approval.

![Recount task — counted fact](stock-tsd-document-exception--03-tsd-exception-recount.png)

## Step 4. Picking the remainder after recount

**Result demonstration.** Recount closed — the queue returned the operator to the remaining pick line: the system never abandons unfinished work. The operator picks the shortened 2 units — the document closes honestly.

**Summary.** After a shortage is reported, the handheld runs the recount and returns the remaining work to the operator.

![Picking the remainder after recount](stock-tsd-document-exception--04-tsd-exception-resume.png)
