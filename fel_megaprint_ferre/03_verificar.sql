BEGIN READ ONLY;
SELECT current_database(), name, state, latest_version FROM ir_module_module
 WHERE name='fel_megaprint_ferre' OR (state<>'uninstalled' AND name IN (
 'ferreteria_fel_nc_annul_qa_fix','ferreteria_fel_nc_annul_qa_fix_ferre',
 'account_fel_megaprint_post_bypass_fixed_ferre','megaprint_fel_block_post_safe_ferre',
 'fel_megaprint_sanitize_v3_ferre','megaprint_fel_credentials_test_ferre','fel_megaprint_annul_patch_ferre'));
SELECT * FROM jb_fel_cutover;
SELECT e.session_id, e.config_id, e.opening_balance, s.state, e.captured, e.approved, e.opened
 FROM jb_fel_empty_session e JOIN pos_session s ON s.id=e.session_id ORDER BY e.session_id;
SELECT count(*) AS anulaciones FROM account_move WHERE fel_annulled IS TRUE;
SELECT company_id,test,kind,count(*) AS operaciones,count(auth) AS autorizaciones,
 count(*) FILTER (WHERE auth IS NULL) AS sin_autorizacion FROM jb_fel_log GROUP BY company_id,test,kind;
SELECT l.id,l.company_id,l.kind,l.reference,l.created FROM jb_fel_log l
 WHERE l.kind='Emisión' AND NOT EXISTS (SELECT 1 FROM account_move m WHERE m.jb_request=l.request_key)
 ORDER BY l.id DESC LIMIT 50;
SELECT id,pruebas_fel,certificador_fel FROM res_company;
SELECT EXISTS(SELECT 1 FROM ir_config_parameter WHERE key='jb.fel.live_db' AND value=current_database()) AS habilitacion_coincide;
ROLLBACK;
