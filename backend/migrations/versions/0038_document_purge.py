"""Permanent purge of removed files (b21, D129).

Removing a file now deletes its documents and every row derived from them. The append-only
triggers stay; ``forbid_mutation()`` lets a DELETE through only inside ``rb_purge_rows``, a
SECURITY DEFINER function owned by reconbench_migrator that turns ``reconbench.purge`` on
around its one DELETE. UPDATE and TRUNCATE stay forbidden everywhere, and ``audit_log``,
``run_manifest``, ``config_version`` and the provider tables can never be deleted from.

Runs as reconbench_migrator (revision 0015). The downgrade restores the strict trigger and
drops the function; purged rows are not restored.
"""

from __future__ import annotations

from reconbench_app.db.migration_sql import execute_sql_block

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

# Append-only tables a purge may delete from. Must match reconbench_app.purge.APPEND_ONLY.
_APPEND_ONLY = (
    "document_version",
    "doc_line",
    "field_evidence",
    "document_identity",
    "link",
    "recon_case",
    "recon_line_result",
    "case_action",
    "ai_line_opinion",
    "consensus_decision",
    "reader_comparison",
)
# Every table a purge deletes from. Must match reconbench_app.purge.PURGE_TABLES.
_PURGE_TABLES = (
    *_APPEND_ONLY,
    "source_file",
    "document",
    "document_text",
    "document_page_image",
    "document_warning",
    "processing_event",
    "duplicate_hold",
    "link_resolution",
    "link_current",
    "case_current",
    "ai_call_log",
    "ai_request",
    "ai_cache",
    "consensus_run",
    "po_line_ledger",
    "ledger_entry",
    "opening_balance",
    "dirty_scope",
    "export_file",
)


def _array(names: tuple[str, ...]) -> str:
    return "ARRAY[" + ", ".join(f"'{name}'" for name in names) + "]"


_UPGRADE = rf"""CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE'
     AND current_user = 'reconbench_migrator'
     AND current_setting('reconbench.purge', true) = 'on'
     AND TG_TABLE_NAME = ANY ({_array(_APPEND_ONLY)}) THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION '% on % is not allowed: rows are append-only', TG_OP, TG_TABLE_NAME
    USING ERRCODE = 'restrict_violation';
END $$;

CREATE FUNCTION rb_purge_rows(p_workspace uuid, p_table text, p_column text, p_ids uuid[])
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE deleted bigint;
BEGIN
  IF NOT (p_table = ANY ({_array(_PURGE_TABLES)})) THEN
    RAISE EXCEPTION 'rb_purge_rows: % is not a purge table', p_table
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_ids IS NULL OR cardinality(p_ids) = 0 THEN
    RETURN 0;
  END IF;
  -- On only for this DELETE; an error aborts the (sub)transaction, which resets it too.
  PERFORM set_config('reconbench.purge', 'on', true);
  EXECUTE format('DELETE FROM %I WHERE workspace_id = $1 AND %I = ANY($2)', p_table, p_column)
    USING p_workspace, p_ids;
  GET DIAGNOSTICS deleted = ROW_COUNT;
  PERFORM set_config('reconbench.purge', 'off', true);
  RETURN deleted;
END $$;

REVOKE ALL ON FUNCTION rb_purge_rows(uuid, text, text, uuid[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION rb_purge_rows(uuid, text, text, uuid[]) TO reconbench_app;"""

_DOWNGRADE = r"""DROP FUNCTION IF EXISTS rb_purge_rows(uuid, text, text, uuid[]);
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% on % is not allowed: rows are append-only', TG_OP, TG_TABLE_NAME
    USING ERRCODE = 'restrict_violation';
END $$;"""


def upgrade() -> None:
    execute_sql_block(_UPGRADE)


def downgrade() -> None:
    execute_sql_block(_DOWNGRADE)
