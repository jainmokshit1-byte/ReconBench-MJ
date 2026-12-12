/**
 * A document still flagged for review that the current reconciliation result Matched.
 * The server decides (`proved_by_reconciliation`); the flag itself is not changed.
 */
export function ProvedBadge() {
  return (
    <span className="status-chip status-success" title="The current reconciliation result matched this invoice. A person has not checked every value.">
      Proved by reconciliation
    </span>
  );
}
