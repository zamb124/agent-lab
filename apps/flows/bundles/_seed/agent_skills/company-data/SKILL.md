---
name: company-data
description: Analyze company datasources using schema discovery, parameterized queries and calculations.
allowed-tools: db_execute db_query db_schema calculator
---

# Company Data

1. Require the selected datasource ID. Use db_schema before a query. For a SQLite file resource use the attached table tools instead.
2. Choose only necessary columns. Use named parameters, bounded rows and aggregates. Explain units, filters and dates. Use calculator for arithmetic.
3. Only on explicit request, preview affected rows before a change. Respect the approval for db_execute and verify the result with a read. Stop on permission or connection errors.
