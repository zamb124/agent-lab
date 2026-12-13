# Document move with containers: pallet inside a line

**Purpose:** move goods by document when they sit in a container — by the pallet, without breaking down the load.

**Problems solved:** the document reserves the whole pallet — contents travel with it; the terminal asks for the container first, then the destination bin — the step order prevents mistakes.

**Result:** the pallet moved under the new bin with all goods inside.

## Step 1. The order reserved the whole pallet

The «least containers» strategy found a homogeneous pallet covering the order: the task line says «haul the container», not «pick 5 pieces». The document card offers to start execution.

![The order reserved the whole pallet](stock-tsd-document-container-move--01-tsd-doc-container-card.png)

## Step 2. Set the destination

After scanning the pallet, scan the destination bin.

![Set the destination](stock-tsd-document-container-move--02-container-target.png)

## Step 3. The flow asked for the container, then destination

The backend picked the flow from the line kind: first the pallet scan, then the destination bin. No unpacking or re-scanning the contents.

![The flow asked for the container, then destination](stock-tsd-document-container-move--03-tsd-doc-container-review.png)

## Step 4. Pallet under the new bin — goods rode inside

**Result demonstration.** The container re-hung under bin B, all 5 coffee units still inside — physically and in the system it was a single «haul the container» operation.

**Summary.** The document picked the hauling flow itself: order scan → pallet → destination → commit.

![Pallet under the new bin — goods rode inside](stock-tsd-document-container-move--04-tsd-doc-container-done.png)
