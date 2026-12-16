BEGIN;
SET LOCAL lock_timeout = '5s';
DO $$
DECLARE expected bigint;
BEGIN
 SELECT count(*) INTO expected FROM jb_backup_annul_v2;
 UPDATE account_move m SET fel_annulled=true FROM jb_backup_annul_v2 b
 WHERE b.id=m.id AND b.company_id=m.company_id AND b.firma_fel IS NOT DISTINCT FROM m.firma_fel;
 IF NOT FOUND AND expected>0 THEN RAISE EXCEPTION 'Sin coincidencias'; END IF;
 IF expected <> (SELECT count(*) FROM account_move WHERE fel_annulled)
 OR EXISTS (SELECT 1 FROM jb_backup_annul_v2 b WHERE NOT EXISTS
 (SELECT 1 FROM account_move m WHERE m.id=b.id AND m.company_id=b.company_id
 AND m.firma_fel IS NOT DISTINCT FROM b.firma_fel AND m.fel_annulled))
 THEN RAISE EXCEPTION 'Revisar diferencias de anulacion'; END IF;
END $$;
SELECT count(*) AS anuladas_despues FROM account_move WHERE fel_annulled;
COMMIT;
