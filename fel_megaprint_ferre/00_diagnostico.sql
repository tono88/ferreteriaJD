-- Diagnóstico de solo lectura antes de la ventana de cambios. Ejecutar en psql.
BEGIN READ ONLY;
SELECT current_database() AS base, current_user AS usuario;
SELECT name, state, latest_version FROM ir_module_module
 WHERE (name ~ '(fel|megaprint|reference_for_payment|bank_reference_search|duplicate_bank_patch|inventory_location_report|cajero_unico)' AND state='installed')
 OR state IN ('to install','to upgrade','to remove') ORDER BY name;
SELECT d.name AS dependencia, m.name AS dependiente
 FROM ir_module_module_dependency d JOIN ir_module_module m ON m.id=d.module_id
 WHERE m.state='installed' AND d.name IN ('ferreteria_fel_nc_annul_qa_fix','ferreteria_fel_nc_annul_qa_fix_ferre',
 'account_fel_megaprint_post_bypass_fixed_ferre','megaprint_fel_block_post_safe_ferre',
 'fel_megaprint_sanitize_v3_ferre','megaprint_fel_credentials_test_ferre','fel_megaprint_annul_patch_ferre');
SELECT id,config_id,state FROM pos_session WHERE state<>'closed';
SELECT session_id,count(*) AS pedidos_borrador FROM pos_order WHERE state='draft' GROUP BY session_id;
SELECT company_id,count(*) AS borradores_venta FROM account_move
 WHERE state='draft' AND move_type IN ('out_invoice','out_refund') GROUP BY company_id;
SELECT count(*) AS anulaciones FROM account_move WHERE fel_annulled IS TRUE;
SELECT to_regclass('public.jb_fel_cutover') AS corte, to_regclass('public.jb_backup_annul_v2') AS respaldo;
ROLLBACK;
