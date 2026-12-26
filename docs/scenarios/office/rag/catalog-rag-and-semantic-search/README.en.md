# Office: RAG indexing and semantic search

**Purpose:** Enable folder indexing and find a document by asking a question.

**Problems solved:** indexing binds the catalog to a search namespace once — everything else is automatic; semantic search understands phrasing in your own words: 'supplier contract' also finds 'supply agreement'.

**Result:** documents are found by meaning, the right one opens straight from results.

## Step 1. Catalog with document for indexing

A catalog with a document is prepared — now we will enable smart search for it. Indexing will allow finding this file by meaning, not just by name.

![Catalog with document for indexing](catalog-rag-and-semantic-search--01-catalog-with-document-for-indexing.png)

## Step 2. RAG indexing modal

The indexing window binds the catalog to a search namespace. Choose a namespace — and the content starts indexing automatically on every change.

![RAG indexing modal](catalog-rag-and-semantic-search--02-rag-indexing-modal.png)

## Step 3. Catalog indexing enabled

Indexing is on — the catalog's documents entered semantic search. Now they are found both by exact query and by phrasing in your own words.

![Catalog indexing enabled](catalog-rag-and-semantic-search--03-catalog-indexing-enabled.png)

## Step 4. Semantic search mode

Semantic search understands meaning, not just exact words: the query 'supplier contract' will also find 'supply agreement'. The mode toggle is next to the search box.

![Semantic search mode](catalog-rag-and-semantic-search--04-semantic-search-mode.png)

## Step 5. Semantic search results

Results are sorted by relevance — the best matching document first. Each shows the fragment where the query meaning matched, so the right file is recognized before opening.

![Semantic search results](catalog-rag-and-semantic-search--05-semantic-search-results.png)

## Step 6. Check the text file encoding

Check the preview in the TXT import dialog. If the text looks garbled, change the encoding. Select OK.

![Check the text file encoding](catalog-rag-and-semantic-search--06-text-import.png)

## Step 7. Document opened from search result

**Result demonstration.** The document opened straight from the search results — no need to go to the catalog and look for it manually.

**Summary.** Compare the open document with the excerpt in the search results.

![Document opened from search result](catalog-rag-and-semantic-search--07-document-opened-from-search-result.png)
