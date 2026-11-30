-- Baseline live-database statistics, last 30 days. READ-ONLY, AGGREGATES ONLY.
--
-- Run (psql; the transaction is READ ONLY, so nothing can be written):
--   docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' < scripts/baseline_live_stats.sql
-- and paste the output back. Every table prints counts of documents / requests / fields
-- only: no file name, document number, vendor name, amount, id or field VALUE.
-- Field names are the fixed schema names (doc_no, grand_total, quantity ...).
-- The free-text column field_evidence.value_text is compared inside the query and is
-- never selected for output.
--
-- Window: rows created/occurred in the last 30 days. Change '30 days' in the sections
-- to move it.

BEGIN READ ONLY;
SET LOCAL statement_timeout = '180s';

\echo
\echo '=== B1a. Documents with an AI reading attempted (h6_vision request in window), by reading_state ==='
\echo '(reading_state is the document state NOW; a document counted once even if retried)'

WITH attempts AS (
  SELECT dv.document_id,
         count(*)                                             AS requests,
         count(*) FILTER (WHERE r.request_state = 'succeeded') AS req_succeeded,
         count(*) FILTER (WHERE r.request_state = 'failed')    AS req_failed,
         max(r.tokens_output)                                  AS max_tokens_out
  FROM ai_request r
  JOIN document_version dv ON dv.id = r.subject_id AND r.subject_type = 'document_version'
  WHERE r.hook = 'h6_vision'
    AND r.created_at >= now() - interval '30 days'
  GROUP BY dv.document_id
)
SELECT d.doc_type::text AS doc_type,
       d.reading_state,
       count(*)                         AS documents,
       sum(a.requests)                  AS requests,
       sum(a.req_failed)                AS failed_requests,
       count(*) FILTER (WHERE a.requests > 1) AS documents_retried
FROM attempts a
JOIN document d ON d.id = a.document_id AND d.withdrawn_at IS NULL
GROUP BY 1, 2
ORDER BY 1, 2;

\echo
\echo '=== B1b. Failed documents: failure code (document.reading_failure_code), by doc type ==='

WITH attempts AS (
  SELECT DISTINCT dv.document_id
  FROM ai_request r
  JOIN document_version dv ON dv.id = r.subject_id AND r.subject_type = 'document_version'
  WHERE r.hook = 'h6_vision' AND r.created_at >= now() - interval '30 days'
)
SELECT d.doc_type::text AS doc_type,
       coalesce(d.reading_failure_code, '(none)') AS failure_code,
       count(*) AS documents
FROM attempts a
JOIN document d ON d.id = a.document_id AND d.withdrawn_at IS NULL
WHERE d.reading_state = 'failed'
GROUP BY 1, 2
ORDER BY 1, 3 DESC;

\echo
\echo '=== B1c. AI reading by page count: attempted / ready / failed / failed with invalid answer (KI-006 pattern) ==='
\echo 'at_cap_requests = vision requests whose output tokens reached 3300 or more (the output cap was about 3386 or 4096)'

WITH req AS (
  SELECT dv.document_id,
         max(coalesce(dv.page_count, (SELECT count(*) FROM document_text t WHERE t.document_version_id = dv.id)::int)) AS page_count,
         count(*)                                                   AS requests,
         count(*) FILTER (WHERE r.tokens_output >= 3300)            AS at_cap_requests,
         count(*) FILTER (WHERE r.error_code = 'invalid_output' OR r.apply_outcome = 'discarded_invalid')
                                                                    AS invalid_requests
  FROM ai_request r
  JOIN document_version dv ON dv.id = r.subject_id AND r.subject_type = 'document_version'
  WHERE r.hook = 'h6_vision' AND r.created_at >= now() - interval '30 days'
  GROUP BY dv.document_id
)
SELECT CASE WHEN q.page_count IS NULL THEN 'unknown'
            WHEN q.page_count = 1 THEN '1'
            WHEN q.page_count = 2 THEN '2'
            WHEN q.page_count = 3 THEN '3'
            WHEN q.page_count <= 5 THEN '4-5'
            ELSE '6+' END                                                   AS pages,
       count(*)                                                             AS docs_attempted,
       count(*) FILTER (WHERE d.reading_state = 'ready')                    AS docs_ready,
       count(*) FILTER (WHERE d.reading_state = 'waiting')                  AS docs_waiting,
       count(*) FILTER (WHERE d.reading_state = 'failed')                   AS docs_failed,
       count(*) FILTER (WHERE d.reading_state = 'failed'
                          AND d.reading_failure_code IN ('AI_READING_ANSWER_INVALID', 'invalid_output')) AS docs_failed_invalid_answer,
       count(*) FILTER (WHERE q.at_cap_requests > 0)                        AS docs_with_cap_request,
       sum(q.requests)                                                      AS requests,
       sum(q.at_cap_requests)                                               AS at_cap_requests,
       sum(q.invalid_requests)                                              AS invalid_requests
FROM req q
JOIN document d ON d.id = q.document_id AND d.withdrawn_at IS NULL
GROUP BY 1
ORDER BY 1;

\echo
\echo '=== B1d. Vision request outcomes (all requests in window) ==='

SELECT r.request_state,
       r.apply_outcome,
       coalesce(r.error_code, r.skip_code, '(none)') AS code,
       count(*) AS requests
FROM ai_request r
WHERE r.hook = 'h6_vision' AND r.created_at >= now() - interval '30 days'
GROUP BY 1, 2, 3
ORDER BY 4 DESC;

\echo
\echo '=== B2. AI-read values: what the person did, per field ==='
\echo 'Population: documents whose first AI version was created in the window and whose CURRENT version is still an AI reading.'
\echo 'A value = one field (or one line cell) that the AI version carries with origin ai.'
\echo 'OCR value = the latest earlier rules version of the same source file (the cross-check).'
\echo 'Outcome classes:'
\echo '  pending                    no person has verified or edited the value yet'
\echo '  verified = AI = OCR        person verified; AI and OCR agreed'
\echo '  verified = AI, OCR differs person verified the AI value although OCR said something else'
\echo '  verified = AI, no OCR      person verified; rules read nothing for this field'
\echo '  changed to OCR value       person typed a value equal to the OCR value'
\echo '  changed to other value     person typed a value equal to neither'
\echo '  removed                    person cleared the value'

WITH ai_ver AS (
  SELECT DISTINCT ON (v.document_id)
         v.id, v.document_id, v.seq, v.source_file_id
  FROM document_version v
  JOIN document d ON d.id = v.document_id AND d.withdrawn_at IS NULL
  WHERE v.reading_method = 'ai'
    AND v.extraction_method = 'ai_first'
    AND v.created_at >= now() - interval '30 days'
  ORDER BY v.document_id, v.seq
),
cur AS (
  SELECT a.document_id, d.current_version_id AS cur_id, d.doc_type::text AS doc_type
  FROM ai_ver a
  JOIN document d ON d.id = a.document_id
  JOIN document_version cv ON cv.id = d.current_version_id
  WHERE cv.reading_method = 'ai'
),
ocr_ver AS (
  SELECT a.document_id,
         (SELECT v.id FROM document_version v
           WHERE v.document_id = a.document_id
             AND v.source_file_id IS NOT DISTINCT FROM a.source_file_id
             AND v.seq < a.seq
             AND v.extraction_method IN ('pdf_text', 'pdf_ocr')
           ORDER BY v.seq DESC LIMIT 1) AS id
  FROM ai_ver a
),
wanted AS (
  SELECT id FROM ai_ver
  UNION SELECT cur_id FROM cur
  UNION SELECT id FROM ocr_ver WHERE id IS NOT NULL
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
ev AS (  -- latest evidence row per (version, line, field)
  SELECT DISTINCT ON (vid, line_no, field_name)
         vid, line_no, field_name, value_text, source, origin, verification
  FROM ev_all
  ORDER BY vid, line_no, field_name, created_at DESC, id DESC
),
trip AS (
  SELECT c.doc_type,
         CASE WHEN a.line_no IS NULL THEN a.field_name ELSE 'line:' || a.field_name END AS field,
         a.value_text AS ai_v,
         f.value_text AS final_v,
         o.value_text AS ocr_v,
         (f.vid IS NOT NULL)                                              AS has_final,
         (f.verification = 'user')                                        AS f_verified,
         (f.source = 'manual' OR f.origin = 'manual')                     AS f_manual
  FROM cur c
  JOIN ai_ver av ON av.document_id = c.document_id
  JOIN ev a ON a.vid = av.id AND a.origin = 'ai'
  LEFT JOIN ev f ON f.vid = c.cur_id
                AND f.line_no IS NOT DISTINCT FROM a.line_no
                AND f.field_name = a.field_name
  LEFT JOIN ocr_ver ov ON ov.document_id = c.document_id
  LEFT JOIN ev o ON o.vid = ov.id
                AND o.line_no IS NOT DISTINCT FROM a.line_no
                AND o.field_name = a.field_name
                AND NOT (o.origin = 'ai' OR o.source = 'ai')
),
norm AS (  -- comparable form: numbers by value, text by letters and digits only
  SELECT doc_type, field, has_final, f_verified, f_manual,
         ai_v IS NULL  AS ai_null,
         final_v IS NULL AS final_null,
         ocr_v IS NULL AS ocr_null,
         CASE WHEN ai_v ~ '^\s*-?[0-9]+(\.[0-9]+)?\s*$' THEN trim_scale(trim(ai_v)::numeric)::text
              ELSE lower(regexp_replace(coalesce(ai_v, ''), '[^0-9A-Za-z]', '', 'g')) END AS ai_n,
         CASE WHEN final_v ~ '^\s*-?[0-9]+(\.[0-9]+)?\s*$' THEN trim_scale(trim(final_v)::numeric)::text
              ELSE lower(regexp_replace(coalesce(final_v, ''), '[^0-9A-Za-z]', '', 'g')) END AS final_n,
         CASE WHEN ocr_v ~ '^\s*-?[0-9]+(\.[0-9]+)?\s*$' THEN trim_scale(trim(ocr_v)::numeric)::text
              ELSE lower(regexp_replace(coalesce(ocr_v, ''), '[^0-9A-Za-z]', '', 'g')) END AS ocr_n
  FROM trip
),
classed AS (
  SELECT doc_type, field,
         CASE
           WHEN NOT has_final OR final_null AND NOT f_manual AND NOT f_verified THEN 'pending'
           WHEN f_manual AND final_null                                          THEN 'removed'
           WHEN f_manual AND NOT ocr_null AND final_n = ocr_n AND final_n <> ai_n THEN 'changed to OCR value'
           WHEN f_manual AND final_n <> ai_n                                     THEN 'changed to other value'
           WHEN f_verified AND ocr_null                                          THEN 'verified = AI, no OCR'
           WHEN f_verified AND ocr_n = ai_n                                      THEN 'verified = AI = OCR'
           WHEN f_verified                                                       THEN 'verified = AI, OCR differs'
           ELSE 'pending'
         END AS outcome
  FROM norm
)
SELECT field,
       count(*)                                                        AS ai_values,
       count(*) FILTER (WHERE outcome = 'pending')                     AS pending,
       count(*) FILTER (WHERE outcome = 'verified = AI = OCR')         AS ver_ai_eq_ocr,
       count(*) FILTER (WHERE outcome = 'verified = AI, OCR differs')  AS ver_ai_ocr_differs,
       count(*) FILTER (WHERE outcome = 'verified = AI, no OCR')       AS ver_ai_no_ocr,
       count(*) FILTER (WHERE outcome = 'changed to OCR value')        AS changed_to_ocr,
       count(*) FILTER (WHERE outcome = 'changed to other value')      AS changed_to_other,
       count(*) FILTER (WHERE outcome = 'removed')                     AS removed
FROM classed
GROUP BY ROLLUP (field)
ORDER BY (field IS NULL), count(*) DESC;

\echo
\echo '=== B2b. Same, by document type (all fields) ==='

WITH ai_ver AS (
  SELECT DISTINCT ON (v.document_id) v.id, v.document_id, v.seq, v.source_file_id
  FROM document_version v
  JOIN document d ON d.id = v.document_id AND d.withdrawn_at IS NULL
  WHERE v.reading_method = 'ai' AND v.extraction_method = 'ai_first'
    AND v.created_at >= now() - interval '30 days'
  ORDER BY v.document_id, v.seq
)
SELECT d.doc_type::text AS doc_type,
       count(*)                                        AS ai_read_documents,
       count(*) FILTER (WHERE cv.reading_method = 'ai') AS still_ai_current,
       count(*) FILTER (WHERE cv.needs_verification)    AS needs_verification_now,
       count(*) FILTER (WHERE d.reading_state = 'ready') AS reading_ready
FROM ai_ver a
JOIN document d ON d.id = a.document_id
JOIN document_version cv ON cv.id = d.current_version_id
GROUP BY 1 ORDER BY 1;

\echo
\echo '=== B3a. Human touches per document: distribution (documents first seen in window, not withdrawn) ==='
\echo 'Touch = a person action in the window on that document: correction, verify-AI-values, reading retry / use-rules / reread-rules,'
\echo 'duplicate decision, link confirm / create / reject (counted on the invoice or document the link starts from),'
\echo 'case action (approve, hold, reject, release, note, confirm_link, change_link), accept-item-match (manual po_line_ref evidence).'
\echo 'class: scanned_ai = current version read by AI; scanned_rules = OCR pages, rules; digital = PDF with no OCR page; structured = XML/CSV'

WITH docs AS (
  SELECT d.id, d.doc_type::text AS doc_type, d.current_version_id,
         CASE
           WHEN cv.reading_method = 'ai' THEN 'scanned_ai'
           WHEN EXISTS (SELECT 1 FROM document_text t
                         WHERE t.document_version_id = d.current_version_id AND t.is_ocr) THEN 'scanned_rules'
           WHEN sf.format::text = 'pdf' THEN 'digital'
           ELSE 'structured'
         END AS class
  FROM document d
  JOIN document_version cv ON cv.id = d.current_version_id
  LEFT JOIN source_file sf ON sf.id = cv.source_file_id
  WHERE d.withdrawn_at IS NULL
    AND d.first_seen_at >= now() - interval '30 days'
),
touches AS (
  SELECT a.target_id AS doc_id, a.action AS kind
  FROM audit_log a
  WHERE a.target_type = 'document'
    AND a.occurred_at >= now() - interval '30 days'
    AND a.action IN ('document.correct', 'document.verify_ai_values', 'document.reading_retry',
                     'document.reading_use_rules', 'document.reread_rules', 'document.duplicate_decide')
  UNION ALL
  SELECT l.from_document_id, a.action
  FROM audit_log a
  JOIN link l ON l.id = a.target_id
  WHERE a.target_type = 'link'
    AND a.occurred_at >= now() - interval '30 days'
    AND a.actor_id IS NOT NULL
    AND a.action IN ('link.confirm', 'link.create', 'link.reject')
  UNION ALL
  SELECT ca.invoice_id, 'case.' || ca.action
  FROM case_action ca
  WHERE ca.occurred_at >= now() - interval '30 days'
  UNION ALL
  SELECT dv.document_id, 'accept_item_match'
  FROM field_evidence e
  JOIN doc_line l ON l.id = e.doc_line_id
  JOIN document_version dv ON dv.id = l.document_version_id
  WHERE e.field_name = 'po_line_ref' AND e.source = 'manual'
    AND e.created_at >= now() - interval '30 days'
),
per_doc AS (
  SELECT d.id, d.doc_type, d.class, count(t.doc_id) AS n
  FROM docs d LEFT JOIN touches t ON t.doc_id = d.id
  GROUP BY d.id, d.doc_type, d.class
)
SELECT doc_type, class,
       count(*)                                  AS documents,
       count(*) FILTER (WHERE n = 0)             AS t0,
       count(*) FILTER (WHERE n = 1)             AS t1,
       count(*) FILTER (WHERE n = 2)             AS t2,
       count(*) FILTER (WHERE n = 3)             AS t3,
       count(*) FILTER (WHERE n = 4)             AS t4,
       count(*) FILTER (WHERE n BETWEEN 5 AND 9) AS t5_9,
       count(*) FILTER (WHERE n >= 10)           AS t10plus,
       round(avg(n), 2)                          AS mean_touches,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY n) AS median,
       percentile_disc(0.9) WITHIN GROUP (ORDER BY n) AS p90
FROM per_doc
GROUP BY ROLLUP (doc_type, class)
ORDER BY doc_type NULLS LAST, class NULLS LAST;

\echo
\echo '=== B3b. Which action types account for the touches (same population) ==='

WITH docs AS (
  SELECT d.id, d.doc_type::text AS doc_type
  FROM document d
  WHERE d.withdrawn_at IS NULL AND d.first_seen_at >= now() - interval '30 days'
),
touches AS (
  SELECT a.target_id AS doc_id, a.action AS kind
  FROM audit_log a
  WHERE a.target_type = 'document' AND a.occurred_at >= now() - interval '30 days'
    AND a.action IN ('document.correct', 'document.verify_ai_values', 'document.reading_retry',
                     'document.reading_use_rules', 'document.reread_rules', 'document.duplicate_decide')
  UNION ALL
  SELECT l.from_document_id, a.action
  FROM audit_log a JOIN link l ON l.id = a.target_id
  WHERE a.target_type = 'link' AND a.occurred_at >= now() - interval '30 days'
    AND a.actor_id IS NOT NULL AND a.action IN ('link.confirm', 'link.create', 'link.reject')
  UNION ALL
  SELECT ca.invoice_id, 'case.' || ca.action
  FROM case_action ca WHERE ca.occurred_at >= now() - interval '30 days'
  UNION ALL
  SELECT dv.document_id, 'accept_item_match'
  FROM field_evidence e
  JOIN doc_line l ON l.id = e.doc_line_id
  JOIN document_version dv ON dv.id = l.document_version_id
  WHERE e.field_name = 'po_line_ref' AND e.source = 'manual' AND e.created_at >= now() - interval '30 days'
)
SELECT t.kind,
       count(*)                              AS touches,
       count(DISTINCT t.doc_id)              AS documents_touched,
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS pct_of_touches
FROM touches t
JOIN docs d ON d.id = t.doc_id
GROUP BY t.kind
ORDER BY touches DESC;

\echo
\echo '=== B3c. Same, split by document type ==='

WITH docs AS (
  SELECT d.id, d.doc_type::text AS doc_type
  FROM document d
  WHERE d.withdrawn_at IS NULL AND d.first_seen_at >= now() - interval '30 days'
),
touches AS (
  SELECT a.target_id AS doc_id, a.action AS kind
  FROM audit_log a
  WHERE a.target_type = 'document' AND a.occurred_at >= now() - interval '30 days'
    AND a.action IN ('document.correct', 'document.verify_ai_values', 'document.reading_retry',
                     'document.reading_use_rules', 'document.reread_rules', 'document.duplicate_decide')
  UNION ALL
  SELECT l.from_document_id, a.action
  FROM audit_log a JOIN link l ON l.id = a.target_id
  WHERE a.target_type = 'link' AND a.occurred_at >= now() - interval '30 days'
    AND a.actor_id IS NOT NULL AND a.action IN ('link.confirm', 'link.create', 'link.reject')
  UNION ALL
  SELECT ca.invoice_id, 'case.' || ca.action
  FROM case_action ca WHERE ca.occurred_at >= now() - interval '30 days'
  UNION ALL
  SELECT dv.document_id, 'accept_item_match'
  FROM field_evidence e
  JOIN doc_line l ON l.id = e.doc_line_id
  JOIN document_version dv ON dv.id = l.document_version_id
  WHERE e.field_name = 'po_line_ref' AND e.source = 'manual' AND e.created_at >= now() - interval '30 days'
)
SELECT d.doc_type, t.kind, count(*) AS touches, count(DISTINCT t.doc_id) AS documents_touched
FROM touches t JOIN docs d ON d.id = t.doc_id
GROUP BY 1, 2 ORDER BY 1, 3 DESC;

\echo
\echo '=== B3d. Case status now vs touched, invoices first seen in window (is a person needed for Matched?) ==='
\echo 'effective_status = computed status plus a person overlay; touched = any case action exists'

SELECT cc.computed_status::text   AS computed_status,
       cc.effective_status::text  AS effective_status,
       cc.human_touched         AS touched,
       count(*)                   AS invoices
FROM case_current cc
JOIN document d ON d.id = cc.invoice_id AND d.withdrawn_at IS NULL
WHERE d.first_seen_at >= now() - interval '30 days'
GROUP BY 1, 2, 3
ORDER BY 4 DESC;

ROLLBACK;
