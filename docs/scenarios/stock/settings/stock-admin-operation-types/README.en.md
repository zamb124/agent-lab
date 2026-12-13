# Warehouse operation types: policies per process

**Purpose:** configure how each warehouse operation works — receiving, moving, shipping adapt to your process.

**Problems solved:** a type's policies are collected in one card — you see which steps the operation requires; changes apply immediately, no restart or programmer needed.

**Result:** the Receipts type policies updated, operations follow your rules.

## Step 1. Open the warehouse operation types

«Settings → Operation types»: each type is the handheld behaviour for its document. The table shows reservation, backorder and putaway policies; a row opens the full editor.

![Open the warehouse operation types](stock-admin-operation-types--01-op-types-table.png)

## Step 2. Open receipt settings

Select the incoming row and enter IN- as the prefix for new documents.

![Open receipt settings](stock-admin-operation-types--02-prefix.png)

## Step 3. Save the settings

Turn off lot creation if the operation should use only existing lots. Save the changes.

![Save the settings](stock-admin-operation-types--03-save-operation.png)

## Step 4. Change the «Receipts» type policies

**Result demonstration.** The editor sets the number prefix «IN-» and disables lot creation: receiving under this type now accepts only an already registered lot and refuses a new one — strict mode for certified supplies.

**Summary.** The operation type is the handheld control panel: every document policy changes in one form and applies at once.

![Change the «Receipts» type policies](stock-admin-operation-types--04-op-type-saved.png)
