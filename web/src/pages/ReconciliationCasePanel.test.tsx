import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CaseDetailResponse, CaseSummary } from "../api/reconciliation";
import { ReconciliationPage } from "./ReconciliationPage";

const getCase = vi.fn();
const summary: CaseSummary = {
  case_id: "case-1",
  run_id: "run-1",
  invoice_id: "invoice-1",
  vendor_id: null,
  invoice_date: "2026-09-05",
  invoice_no: "INV-SYN-1",
  canonical_doc_no: "INVSYN1",
  computed_status: "needs_review",
  overlay: null,
  effective_status: "needs_review",
  severity_rank: 2,
  human_touched: false,
  version: 1,
  reason_codes: [],
  po_nos: [],
  grn_nos: [],
  invoice_taxable: "100.00",
  invoice_total: "118.00",
  expected_taxable: "100.00",
  variance: "0.00",
  at_risk: "0.00",
  is_stale: false,
};
const detail = {
  case: { id: "case-1", case_id: "case-1", invoice_no: "INV-SYN-1", effective_status: "needs_review", overlay: null, etag_version: 1, checks: [] },
  lines: [],
  documents: [],
  history: [],
} as unknown as CaseDetailResponse;

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: (options: { count: number }) => ({
    getVirtualItems: () => Array.from({ length: options.count }, (_, index) => ({ index, start: index * 36, end: (index + 1) * 36 })),
    getTotalSize: () => options.count * 36,
  }),
}));
vi.mock("../auth/useAuth", () => ({ useAuth: () => ({ user: { csrf_token: "csrf" }, hasCapability: () => false }) }));
vi.mock("../contexts/usePeriod", () => ({ usePeriod: () => ({ period: "2026-09" }) }));
vi.mock("../api/ingestion", () => ({ correctDocument: vi.fn(), getDocumentDetails: vi.fn(), listCurrentDocuments: vi.fn() }));
vi.mock("../api/reconciliation", () => ({
  addCaseAction: vi.fn(),
  bulkCaseAction: vi.fn(),
  createReconciliationExport: vi.fn(),
  createReconciliationRun: vi.fn(),
  downloadReconciliationExport: vi.fn(),
  getReconciliationExport: vi.fn(),
  getReconciliationCase: (...args: unknown[]) => getCase(...args),
  getReasonCodes: () => Promise.resolve({ items: [] }),
  getReconciliationKpis: () => Promise.resolve({}),
  getReconciliationRun: vi.fn(),
  listRecentReconciliationRuns: () => Promise.resolve([]),
  listReconciliationCases: () => Promise.resolve({ items: [summary], next_cursor: null }),
  retryReconciliationExport: vi.fn(),
  runManualReconciliation: vi.fn(),
}));

afterEach(() => {
  cleanup();
  getCase.mockReset();
});

describe("case panel for the case already in the URL", () => {
  it("opens the detail when its row is clicked although case_id is already set", async () => {
    // The first load fails, so the URL names a case whose panel is not open.
    getCase.mockRejectedValueOnce(new Error("temporary failure")).mockResolvedValue({ value: detail, etag: '"1"' });
    render(
      <MemoryRouter initialEntries={["/reconciliation?case_id=case-1&run_id="]}>
        <ReconciliationPage />
      </MemoryRouter>,
    );
    await waitFor(() => expect(getCase).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("dialog", { name: /Loading/ })).toBeNull();
    expect(document.querySelector(".case-panel")).toBeNull();

    fireEvent.click(await screen.findByText("INV-SYN-1"));

    await waitFor(() => expect(document.querySelector(".case-panel")).not.toBeNull());
    expect(getCase).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("heading", { name: "INV-SYN-1" })).toBeTruthy();
  });
});
