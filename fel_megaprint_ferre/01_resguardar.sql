BEGIN;
CREATE TABLE jb_backup_annul_v2 AS SELECT id, company_id, firma_fel FROM account_move WHERE fel_annulled IS TRUE;
ALTER TABLE jb_backup_annul_v2 ADD PRIMARY KEY (id);
SELECT count(*) AS anuladas_antes FROM jb_backup_annul_v2;
COMMIT;
