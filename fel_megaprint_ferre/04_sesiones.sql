BEGIN READ ONLY;
SELECT current_database(), latest_version, state FROM ir_module_module WHERE name='fel_megaprint_ferre';
SELECT * FROM jb_fel_cutover;
SELECT s.id, c.name, s.state, s.start_at, s.cash_register_balance_start AS saldo,
       e.session_id IS NOT NULL AS candidata, e.approved AS aprobada_utc, e.opened AS apertura_utc,
       (SELECT count(*) FROM pos_order o WHERE o.session_id=s.id) AS pedidos,
       (SELECT count(*) FROM account_bank_statement_line l WHERE l.pos_session_id=s.id) AS movimientos
FROM pos_session s JOIN pos_config c ON c.id=s.config_id
LEFT JOIN jb_fel_empty_session e ON e.session_id=s.id
WHERE s.state<>'closed' OR e.session_id IS NOT NULL ORDER BY s.id;
SELECT count(*) AS protegidas, count(m.id) AS coinciden,
       (SELECT count(*) FROM account_move WHERE fel_annulled) AS anuladas
FROM jb_backup_annul_v2 b LEFT JOIN account_move m ON m.id=b.id AND m.company_id=b.company_id
 AND m.firma_fel IS NOT DISTINCT FROM b.firma_fel AND m.fel_annulled;
ROLLBACK;
