# Plan: permanent delete and fresh re-upload (b21)

Owner decision, 11 Nov 2026: do all three phases. Removing a file permanently deletes its
documents and everything derived from them. Uploading the same bytes again is a new file and
a new document, read from scratch, with a new AI call where AI applies. The audit log stays
intact (hash chain unbroken). This reverses TR-DAT-4 and TR-DAT-7 for removed files only.

## Facts the plan rests on (checked 11 Nov on a migrated throwaway DB and live, read-only)
- Every foreign key is NO ACTION (`ai_request.ai_cache_id` is SET NULL), so deletes must run
  child-first.
- `forbid_mutation()` blocks UPDATE, DELETE and TRUNCATE on 16 append-only tables.
- Live connects as a superuser login role, so database permissions do not protect history on
  live. Only the triggers do. The new guard must work through the trigger.
- Page images and page text live in the database. File bytes and export workbooks are in the
  object store. File keys were `{workspace}/sha256/{sha}`, shared by every upload of the same bytes.
- Run manifests hold IDs only, no values. Recon cases and line results hold values.

## Design
One unit of deletion is a **file** (the Remove button acts on files). Archive children go with
their ZIP.

1. **Guard (migration 0038).**
   - Add a role `reconbench_purger` (NOLOGIN) with SELECT and DELETE on the tables a purge
     touches.
   - Grant it to `reconbench_app` with `INHERIT FALSE, SET TRUE`: the app gets nothing until it
     runs `SET LOCAL ROLE reconbench_purger`.
   - Change `forbid_mutation()` to allow **DELETE only** when `current_user` is that role, and
     only on the tables a purge needs.
   - Still forbidden even under the purge role: UPDATE, TRUNCATE, and DELETE on `audit_log`,
     `run_manifest`, `config_version` and the provider tables.
2. **Purge (`reconbench_app/purge.py`).** It runs in the same transaction as the existing remove
   steps: withdraw, release held copies, mark ledgers dirty. So a delete either completes or
   leaves nothing changed.
   - Compute the closure:
     - files: the file plus its archive children;
     - versions: those read from those files, plus versions derived from them, plus consensus
       result versions;
     - documents: those left with no versions.
   - Collect every row that points at those (a FK-ordered list).
   - Delete as the purge role.
   - Write one `file.purge` audit row with counts and IDs, no values.
   - Queue a job that deletes the stored objects after commit, with procrastinate retries.
3. **Reconciliation dependencies (PO/GRN used by other invoices).** Any reconciliation case
   that used a purged document, line or link is deleted whole, with its line results, actions,
   AI opinions and current-case pointer. Exports built from those runs are deleted.
   - The affected invoices show as not yet reconciled until the next run.
   - Their links to the purged document are gone, and mapping is re-queued for them.
   - The remove call is **refused (409)** when other invoices would lose cases or links, unless
     `confirm_dependents=true` is sent.
   - `GET /files/{id}/delete-impact` lists what would go. The web confirm dialog shows it.
4. **Guards against harm.**
   - The purge is refused while:
     - the file is queued or parsing;
     - an AI request for its versions is not finished;
     - a reconciliation run is queued or running in the workspace.
   - Documents with versions from another live file keep those versions. Only the removed
     file's versions go, and the current version is re-pointed.
   - All sets are scoped to one workspace.
5. **Fresh re-upload (Phase 1).**
   - New uploads store bytes at `{workspace}/files/{file_id}`, so a late object delete can
     never hit a new upload of the same bytes.
   - A legacy removed row for the same bytes (from before b21) is purged first, then a new row
     is inserted. Nothing is reactivated.
   - With the rows gone, the identity lookup, AI cache and duplicate gates have nothing old to
     find, so no change is needed there.
6. **AI cache (Phase 2).** Purge the cache rows used or written by the purged requests: by id,
   by `cache_key`, and by `document_hash` = the purged versions' content hashes. A re-upload
   then misses the cache and calls the reader again (scanned and switch on AI only).
7. **Legacy clean-up.** `python -m reconbench_app.purge --workspace <id> [--apply]` purges the
   files already removed before b21. Without `--apply` it is a dry run that prints counts.

## Not deleted (by design)
- `audit_log` rows. Older `document.correct` rows can hold corrected values; the hash chain
  forbids editing them.
- Reconciliation runs and run manifests (IDs only).
- Vendor master records, aliases and CSV layout profiles: shared configuration, not document
  data.
- Queue job rows: they hold IDs only, and the jobs no-op on missing rows.
- Backups in `reconbench-archive`.

## Tests
- **Integration on a throwaway DB:**
  - upload → remove → re-upload gives a new file ID, a new document ID and version seq 1;
  - zero rows left for the old IDs in every table (catalog-driven check);
  - a stub AI reader is called again (cache miss);
  - unrelated documents are byte-identical before and after;
  - removing a PO with reconciled invoices gives 409 without confirmation, and with
    confirmation clears exactly those cases;
  - the audit chain still verifies;
  - the purge works under `reconbench_app`;
  - the trigger still blocks UPDATE and app-role DELETE.
- **Coverage test:** every FK into a purged table is handled by `purge.py`, so a new FK fails CI
  until it is handled.
- **Before live:**
  - take a backup;
  - run the dry-run CLI;
  - rehearse on a restored copy of live.
