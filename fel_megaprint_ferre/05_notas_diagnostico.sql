-- Odoo 18 / R13.3 o R13.4. Sin claves, datos de clientes ni XML.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10s';
SELECT name,latest_version,state FROM ir_module_module WHERE name='fel_megaprint_ferre';
SELECT m.id,m.state,m.invoice_date,m.date,m.invoice_date_due,m.amount_total,
       r.name AS origen,m.reversed_entry_id,m.factura_original_id,
       (NULLIF(m.firma_fel,'') IS NOT NULL) AS con_firma,
       l.created AS intento_utc,l.reference,l.request_key,l.diagnostic,
       (l.auth IS NOT NULL) AS autorizacion_local,l.checked AS consulta_utc
FROM account_move m
LEFT JOIN account_move r ON r.id=coalesce(m.reversed_entry_id,m.factura_original_id)
LEFT JOIN jb_fel_log l ON l.company_id=m.company_id AND l.kind='Emisión'
 AND (l.reference='move/'||m.id::text OR l.request_key=m.jb_request)
WHERE m.move_type='out_refund' AND (m.id IN (8151,8886,9316) OR r.name='PUEV/2026/0601')
ORDER BY m.id;
SELECT l.created,l.reference,l.amount_key,l.diagnostic,l.auth IS NOT NULL AS autorizada
FROM jb_fel_log l WHERE l.kind='Emisión' AND l.test IS FALSE AND
 (l.amount_key LIKE 'NCRE/%' OR l.amount_key IS NULL) AND NOT EXISTS
 (SELECT 1 FROM account_move m WHERE m.jb_request=l.request_key)
ORDER BY l.created DESC LIMIT 25;
ROLLBACK;
