-- Digital-invoice baseline from the live app: rules reading vs the person's final values.
-- READ-ONLY, AGGREGATES ONLY (no field value, name, number or id is selected for output).
--
-- Run (PowerShell):
--   Get-Content scripts/baseline_digital_stats.sql | docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1'
-- Window: documents first seen in the last :days days (default 14; set -v days=N or edit below).
--
-- Population: PDF invoices, not withdrawn, with NO OCR page in any version (digital), whose current
-- version is not an AI reading.
-- Rules reading = the FIRST version read by the rules (extraction_method pdf_text / pdf_ocr).
-- Final value = the latest evidence on the CURRENT version. A final value counts as the person's
-- truth only when it is person-verified (verification = user) or typed (source = manual).
-- Everything else is reported as 'unreviewed' and is NOT scored.
-- Outcome per reviewed value: correct = rules value equals the final value (numbers by value,
-- text by letters and digits only); wrong = rules value differs; missing = the rules read nothing.
-- Limits: a value the rules read and the person deleted is not seen; lines are matched by line
-- number, so a person who adds or deletes a line can shift later rows.

\if :{?days}
\else
\set days 14
\endif

BEGIN READ ONLY;
SET LOCAL statement_timeout = '180s';

\echo
\echo '=== D1. Population and rules-reading flags ==='
WITH
pop AS (
  SELECT d.id AS document_id, d.current_version_id AS cur_id, d.reading_state
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.doc_type = 'invoice'
    AND d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - (:days * interval '1 day')
    AND sf.format::text = 'pdf'
    AND cv.reading_method IS DISTINCT FROM 'ai'
    AND NOT EXISTS (
      SELECT 1 FROM document_text t
      JOIN document_version v ON v.id = t.document_version_id
      WHERE v.document_id = d.id AND t.is_ocr)
),
rv AS (
  SELECT p.document_id, p.cur_id, p.reading_state,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = p.document_id
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq LIMIT 1) AS id
  FROM pop p
),
cur AS (SELECT r.document_id, r.id AS rules_id, r.cur_id, r.reading_state FROM rv r)
SELECT count(*)                                              AS digital_invoices,
       count(*) FILTER (WHERE c.rules_id IS NULL)            AS no_rules_version,
       count(*) FILTER (WHERE c.cur_id IS DISTINCT FROM c.rules_id) AS saved_a_later_version,
       count(*) FILTER (WHERE rvv.needs_verification)        AS rules_flagged_needs_verification,
       count(*) FILTER (WHERE NOT rvv.needs_verification)    AS rules_unflagged,
       count(*) FILTER (WHERE cvv.needs_verification)        AS still_flagged_now,
       count(*) FILTER (WHERE c.reading_state <> 'ready')    AS reading_not_ready
FROM cur c
LEFT JOIN document_version rvv ON rvv.id = c.rules_id
LEFT JOIN document_version cvv ON cvv.id = c.cur_id;

\echo
\echo '=== D1b. Why the rules reading was flagged (verification_reasons on the rules version) ==='
WITH
pop AS (
  SELECT d.id AS document_id, d.current_version_id AS cur_id, d.reading_state
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.doc_type = 'invoice'
    AND d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - (:days * interval '1 day')
    AND sf.format::text = 'pdf'
    AND cv.reading_method IS DISTINCT FROM 'ai'
    AND NOT EXISTS (
      SELECT 1 FROM document_text t
      JOIN document_version v ON v.id = t.document_version_id
      WHERE v.document_id = d.id AND t.is_ocr)
),
rv AS (
  SELECT p.document_id, p.cur_id, p.reading_state,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = p.document_id
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq LIMIT 1) AS id
  FROM pop p
)
SELECT reason, count(DISTINCT document_id) AS documents
FROM (
  SELECT r.document_id, unnest(v.verification_reasons) AS reason
  FROM rv r JOIN document_version v ON v.id = r.id
) x
GROUP BY reason ORDER BY documents DESC;

\echo
\echo '=== D2. Per field: rules value vs the person''s reviewed final value (digital invoices) ==='
\echo 'reviewed = scored; unreviewed = final value not person-verified (not scored)'
WITH
pop AS (
  SELECT d.id AS document_id, d.current_version_id AS cur_id, d.reading_state
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.doc_type = 'invoice'
    AND d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - (:days * interval '1 day')
    AND sf.format::text = 'pdf'
    AND cv.reading_method IS DISTINCT FROM 'ai'
    AND NOT EXISTS (
      SELECT 1 FROM document_text t
      JOIN document_version v ON v.id = t.document_version_id
      WHERE v.document_id = d.id AND t.is_ocr)
),
rv AS (
  SELECT p.document_id, p.cur_id, p.reading_state,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = p.document_id
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq LIMIT 1) AS id
  FROM pop p
),
wanted AS (
  SELECT id FROM rv WHERE id IS NOT NULL UNION SELECT cur_id FROM rv
),
ev_all AS (
  SELECT e.document_version_id AS vid, NULL::int AS line_no, e.field_name,
         e.value_text, e.source, e.origin, e.verification, e.created_at, e.id
  FROM field_evidence e
  WHERE e.document_version_id IN (SELECT id FROM wanted)
  UNION ALL
  SELECT l.document_version_id, l.line_no, e.field_name,
         e.value_text, e.source, e.origin, e.verification, e.created_at, e.id
  FROM field_evidence e
  JOIN doc_line l ON l.id = e.doc_line_id
  WHERE l.document_version_id IN (SELECT id FROM wanted)
),
ev AS (
  SELECT DISTINCT ON (vid, line_no, field_name)
         vid, line_no, field_name, value_text, source, origin, verification
  FROM ev_all
  ORDER BY vid, line_no, field_name, created_at DESC, id DESC
),
pairs AS (
  SELECT r.document_id,
         CASE WHEN f.line_no IS NULL THEN f.field_name ELSE 'line:' || f.field_name END AS field,
         f.value_text AS final_v, o.value_text AS rules_v,
         (f.verification = 'user' OR f.source = 'manual') AS reviewed
  FROM rv r
  JOIN ev f ON f.vid = r.cur_id
  LEFT JOIN ev o ON o.vid = r.id
                AND o.line_no IS NOT DISTINCT FROM f.line_no
                AND o.field_name = f.field_name
),
normed AS (
  SELECT document_id, field, reviewed,
         rules_v IS NULL AS rules_null,
         CASE WHEN final_v ~ '^\s*-?[0-9]+(\.[0-9]+)?\s*$' THEN trim_scale(trim(final_v)::numeric)::text
              ELSE lower(regexp_replace(coalesce(final_v, ''), '[^0-9A-Za-z]', '', 'g')) END AS final_n,
         CASE WHEN rules_v ~ '^\s*-?[0-9]+(\.[0-9]+)?\s*$' THEN trim_scale(trim(rules_v)::numeric)::text
              ELSE lower(regexp_replace(coalesce(rules_v, ''), '[^0-9A-Za-z]', '', 'g')) END AS rules_n
  FROM pairs
),
classed AS (
  SELECT document_id, field,
         CASE WHEN NOT reviewed THEN 'unreviewed'
              WHEN rules_null THEN 'missing'
              WHEN final_n = rules_n THEN 'correct'
              ELSE 'wrong' END AS outcome
  FROM normed
)
SELECT field,
       count(DISTINCT document_id)                         AS documents,
       count(*) FILTER (WHERE outcome <> 'unreviewed')     AS reviewed_values,
       count(*) FILTER (WHERE outcome = 'correct')         AS correct,
       count(*) FILTER (WHERE outcome = 'wrong')           AS wrong,
       count(*) FILTER (WHERE outcome = 'missing')         AS missing,
       count(*) FILTER (WHERE outcome = 'unreviewed')      AS unreviewed,
       round(100.0 * count(*) FILTER (WHERE outcome = 'correct')
             / nullif(count(*) FILTER (WHERE outcome <> 'unreviewed'), 0), 0) AS correct_pct
FROM classed
GROUP BY ROLLUP (field)
ORDER BY (field IS NULL), count(*) FILTER (WHERE outcome <> 'unreviewed') DESC;

\echo
\echo '=== D3. Lines: rules line count vs final line count, per document ==='
WITH
pop AS (
  SELECT d.id AS document_id, d.current_version_id AS cur_id, d.reading_state
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.doc_type = 'invoice'
    AND d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - (:days * interval '1 day')
    AND sf.format::text = 'pdf'
    AND cv.reading_method IS DISTINCT FROM 'ai'
    AND NOT EXISTS (
      SELECT 1 FROM document_text t
      JOIN document_version v ON v.id = t.document_version_id
      WHERE v.document_id = d.id AND t.is_ocr)
),
rv AS (
  SELECT p.document_id, p.cur_id, p.reading_state,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = p.document_id
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq LIMIT 1) AS id
  FROM pop p
)
SELECT CASE WHEN r.id IS NULL THEN 'no rules version'
            WHEN rl.n = fl.n THEN 'same count'
            WHEN rl.n < fl.n THEN 'rules read fewer lines'
            ELSE 'rules read more lines' END AS comparison,
       count(*)                       AS documents,
       sum(abs(rl.n - fl.n))          AS line_difference_total
FROM rv r
CROSS JOIN LATERAL (SELECT count(*) AS n FROM doc_line l WHERE l.document_version_id = r.id) rl
CROSS JOIN LATERAL (SELECT count(*) AS n FROM doc_line l WHERE l.document_version_id = r.cur_id) fl
GROUP BY 1 ORDER BY 2 DESC;

\echo
\echo '=== D4. Human touches per digital invoice (distribution) ==='
WITH
pop AS (
  SELECT d.id AS document_id, d.current_version_id AS cur_id, d.reading_state
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.doc_type = 'invoice'
    AND d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - (:days * interval '1 day')
    AND sf.format::text = 'pdf'
    AND cv.reading_method IS DISTINCT FROM 'ai'
    AND NOT EXISTS (
      SELECT 1 FROM document_text t
      JOIN document_version v ON v.id = t.document_version_id
      WHERE v.document_id = d.id AND t.is_ocr)
),
rv AS (
  SELECT p.document_id, p.cur_id, p.reading_state,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = p.document_id
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq LIMIT 1) AS id
  FROM pop p
),
touches AS (
  SELECT a.target_id AS doc_id, a.action AS kind
  FROM audit_log a
  WHERE a.target_type = 'document' AND a.occurred_at >= now() - (:days * interval '1 day')
    AND a.action IN ('document.correct', 'document.verify_ai_values', 'document.reading_retry',
                     'document.reading_use_rules', 'document.reread_rules', 'document.duplicate_decide')
  UNION ALL
  SELECT l.from_document_id, a.action
  FROM audit_log a JOIN link l ON l.id = a.target_id
  WHERE a.target_type = 'link' AND a.occurred_at >= now() - (:days * interval '1 day')
    AND a.actor_id IS NOT NULL AND a.action IN ('link.confirm', 'link.create', 'link.reject')
  UNION ALL
  SELECT ca.invoice_id, 'case.' || ca.action
  FROM case_action ca WHERE ca.occurred_at >= now() - (:days * interval '1 day')
  UNION ALL
  SELECT dv.document_id, 'accept_item_match'
  FROM field_evidence e
  JOIN doc_line l ON l.id = e.doc_line_id
  JOIN document_version dv ON dv.id = l.document_version_id
  WHERE e.field_name = 'po_line_ref' AND e.source = 'manual'
    AND e.created_at >= now() - (:days * interval '1 day')
),
per_doc AS (
  SELECT r.document_id, count(t.doc_id) AS n
  FROM rv r LEFT JOIN touches t ON t.doc_id = r.document_id
  GROUP BY r.document_id
)
SELECT count(*) AS documents,
       count(*) FILTER (WHERE n = 0)             AS t0,
       count(*) FILTER (WHERE n BETWEEN 1 AND 2) AS t1_2,
       count(*) FILTER (WHERE n BETWEEN 3 AND 5) AS t3_5,
       count(*) FILTER (WHERE n BETWEEN 6 AND 9) AS t6_9,
       count(*) FILTER (WHERE n >= 10)           AS t10plus,
       round(avg(n), 2)                          AS mean_touches,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY n) AS median,
       percentile_disc(0.9) WITHIN GROUP (ORDER BY n) AS p90
FROM per_doc;

\echo
\echo '=== D4b. Which action types account for them ==='
WITH
pop AS (
  SELECT d.id AS document_id, d.current_version_id AS cur_id, d.reading_state
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.doc_type = 'invoice'
    AND d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - (:days * interval '1 day')
    AND sf.format::text = 'pdf'
    AND cv.reading_method IS DISTINCT FROM 'ai'
    AND NOT EXISTS (
      SELECT 1 FROM document_text t
      JOIN document_version v ON v.id = t.document_version_id
      WHERE v.document_id = d.id AND t.is_ocr)
),
rv AS (
  SELECT p.document_id, p.cur_id, p.reading_state,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = p.document_id
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq LIMIT 1) AS id
  FROM pop p
),
touches AS (
  SELECT a.target_id AS doc_id, a.action AS kind
  FROM audit_log a
  WHERE a.target_type = 'document' AND a.occurred_at >= now() - (:days * interval '1 day')
    AND a.action IN ('document.correct', 'document.verify_ai_values', 'document.reading_retry',
                     'document.reading_use_rules', 'document.reread_rules', 'document.duplicate_decide')
  UNION ALL
  SELECT l.from_document_id, a.action
  FROM audit_log a JOIN link l ON l.id = a.target_id
  WHERE a.target_type = 'link' AND a.occurred_at >= now() - (:days * interval '1 day')
    AND a.actor_id IS NOT NULL AND a.action IN ('link.confirm', 'link.create', 'link.reject')
  UNION ALL
  SELECT ca.invoice_id, 'case.' || ca.action
  FROM case_action ca WHERE ca.occurred_at >= now() - (:days * interval '1 day')
  UNION ALL
  SELECT dv.document_id, 'accept_item_match'
  FROM field_evidence e
  JOIN doc_line l ON l.id = e.doc_line_id
  JOIN document_version dv ON dv.id = l.document_version_id
  WHERE e.field_name = 'po_line_ref' AND e.source = 'manual'
    AND e.created_at >= now() - (:days * interval '1 day')
)
SELECT t.kind, count(*) AS touches, count(DISTINCT t.doc_id) AS documents_touched
FROM touches t JOIN rv r ON r.document_id = t.doc_id
GROUP BY t.kind ORDER BY touches DESC;

\echo
\echo '=== D5. Case status of these invoices now ==='
WITH
pop AS (
  SELECT d.id AS document_id, d.current_version_id AS cur_id, d.reading_state
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.doc_type = 'invoice'
    AND d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - (:days * interval '1 day')
    AND sf.format::text = 'pdf'
    AND cv.reading_method IS DISTINCT FROM 'ai'
    AND NOT EXISTS (
      SELECT 1 FROM document_text t
      JOIN document_version v ON v.id = t.document_version_id
      WHERE v.document_id = d.id AND t.is_ocr)
),
rv AS (
  SELECT p.document_id, p.cur_id, p.reading_state,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = p.document_id
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq LIMIT 1) AS id
  FROM pop p
)
SELECT cc.computed_status::text AS computed_status, cc.effective_status::text AS effective_status,
       cc.human_touched AS touched, count(*) AS invoices
FROM rv r JOIN case_current cc ON cc.invoice_id = r.document_id
GROUP BY 1, 2, 3 ORDER BY 4 DESC;

ROLLBACK;
