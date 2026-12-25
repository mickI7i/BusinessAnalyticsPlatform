# Legacy demo inventory reconciliation

Older demo generation could reduce physical stock while leaving receipt quantities untouched. New demo histories use the stock helpers for both receipts and sales.

## Scope

Use this procedure only for the original single-business demo with zero opening stock and identifiable purchase receipts. Imports, manual adjustments, mixed histories and partial repairs require separate investigation. Preserve the excess-layer guard. Complete any required [schema upgrade](FINANCIAL_PRECISION.md) before using the current models.

## Read-only review

Run `python -m modules.reconcile_demo` from the project root. The command checks the configured local target and prints a plan identifier and per-product quantities and values. Save evidence outside the repository.

The replay checks the demo marker, receipt sources, sale costs, movement deltas and running balances. It compares FIFO closing layers in posting and business-date order. Dates within a demo month may be out of posting order. Stop if evidence is incomplete or the closing quantities disagree. If no changes are pending, no repair is needed.

## Approved repair only

1. Review the proposed changes and obtain explicit approval for the exact identifier. The identifier detects changes and does not grant permission.
2. Confirm the target, pause writers and verify a fresh backup by restoring an isolated copy and checking integrity.
3. Repeat the preview and stop on any identifier change. Never substitute an unreviewed identifier.
4. Only for an approved plan, use `modules.reconcile_demo.apply_reviewed(engine, approved_review_id)`. The serializable transaction replays the evidence, updates changed remaining quantities and validates the result before commit.
5. Repeat the preview independently. Confirm zero pending changes and reconcile physical stock, layer quantities and valuation per product. Check that all unrelated records and preferences are unchanged before resuming writes.
