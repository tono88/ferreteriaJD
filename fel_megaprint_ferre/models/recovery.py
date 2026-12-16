"""Manager-only accounting recovery. No signature, registration or POS replay."""
import uuid
from datetime import datetime

import requests
from lxml import etree
from odoo import models
from odoo.exceptions import UserError
from psycopg2 import IntegrityError

from .clean import _sanitize_dte_xml
from .engine import Hold, fingerprint, identity, one, parse, sale_keys, validate
from .operations import client, LEGACY, _RECOVERY


def check_dte(move, xml):
    doc = parse(xml)
    auth = one(doc, "NumeroAutorizacion")
    expected = str(uuid.UUID(move.firma_fel.strip())).upper()
    if validate(xml, fingerprint(xml)) != expected:
        raise Hold("Autorización incorrecta.")
    for field, tag in ((move.serie_fel, "Serie"), (move.numero_fel, "Numero")):
        if field and field.strip().upper() != auth.get(tag).strip().upper():
            raise Hold("La serie o el número FEL no coinciden.")
    original = one(one(doc, "DatosEmision"), "DatosGenerales")
    if original is None or not move.invoice_date:
        raise Hold("Falta la fecha original.")
    stamp = original.get("FechaHoraEmision", "")
    if "T" not in stamp or datetime.fromisoformat(stamp).date() != move.invoice_date:
        raise Hold("La fecha de la factura no coincide.")
    proposed = parse(_sanitize_dte_xml(etree.tostring(move.dte_documento(), encoding="unicode")))
    # Preserve the original time only after checking the issue date.
    one(proposed, "DatosGenerales").set("FechaHoraEmision", stamp)
    if fingerprint(etree.tostring(proposed)) != fingerprint(xml):
        raise Hold("El contenido fiscal difiere del XML certificado. Conciliar sin emitir.")
    return expected


class Recovery(models.Model):
    _inherit = "account.move"

    def action_post_without_fel(self):
        self.ensure_one()
        self.check_access("write")
        if not self.env.user.has_group("account.group_account_manager") or self.company_id not in self.env.companies:
            raise UserError("Solo el responsable contable de la empresa puede recuperar un DTE.")
        if self.env["ir.module.module"].sudo().search_count([
                ("name", "in", LEGACY), ("state", "in", ["installed", "to upgrade", "to remove"])]):
            raise UserError("Retire las extensiones anteriores antes de recuperar el documento.")
        if (self.state != "draft" or self.move_type not in ("out_invoice", "out_refund")
                or not self.requiere_certificacion("megaprint") or self.fel_annulled
                or self.jb_annul_request or not self.firma_fel or not self.invoice_date):
            raise UserError("Se requiere una factura o nota de crédito en borrador con UUID previo y sin anulación.")
        self._jb_environment()
        try:
            with self.env.cr.savepoint():
                return self._jb_restore_verified()
        except (Hold, ValueError, requests.RequestException, etree.XMLSyntaxError, IntegrityError) as exc:
            raise UserError(str(exc) if isinstance(exc, Hold) else
                            "No se pudo verificar y vincular el DTE. No se solicitó una emisión.") from None

    def _jb_restore_verified(self):
        cr = self.env.cr
        uid = str(uuid.UUID(self.firma_fel.strip())).upper()
        test = bool(self.company_id.pruebas_fel)
        company = self.company_id.id
        journal = self.journal_id.id
        source = "move/%s" % self.id
        scope = [company, cr.dbname] if test else company
        key = identity(scope, test, "Emisión", source)
        for lock in (key, "anular/" + uid, "jb-restore/" + uid):
            cr.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))", (lock,))
            if not cr.fetchone()[0]:
                raise Hold("Documento en proceso. No repita la operación.")
        self.flush_recordset()
        cr.execute("SELECT id FROM account_move WHERE id=%s AND state='draft' FOR UPDATE SKIP LOCKED", (self.id,))
        if not cr.fetchone():
            raise Hold("Documento ocupado o publicado.")
        cr.execute("SELECT 1 FROM account_move WHERE id<>%s AND upper(trim(firma_fel))=%s LIMIT 1", (self.id, uid))
        if cr.fetchone():
            raise Hold("Otro asiento ya contiene este UUID.")
        origins = [source] + ["pos/" + order.uuid for order in self.sudo().pos_order_ids if order.uuid]
        with self.env.registry.cursor() as other:
            other.execute("""SELECT request_key,test,company_id,journal_id,kind,auth,digest,source
                            FROM jb_fel_log WHERE upper(auth)=%s OR source=ANY(%s) OR request_key=%s""",
                          (uid, origins + ["anular/" + uid], self.jb_request or ""))
            rows = other.fetchall()
        if len(rows) > 1 or (self.jb_request and not rows):
            raise Hold("Hay intentos FEL contradictorios. Revisar Seguimiento MegaPrint.")
        if rows:
            old = rows[0]
            if (old[1:6] != (test, company, journal, "Emisión", uid) or old[7] not in origins
                    or (self.jb_request and self.jb_request != old[0])):
                raise Hold("Existe una anulación o una solicitud distinta o pendiente.")
            key = old[0]
        xml = client(self.journal_id, test).download(uid)
        check_dte(self, xml)
        digest = fingerprint(xml)
        if rows and old[6] != digest:
            raise Hold("El XML no coincide con la bitácora.")
        if not rows:
            amount, basket, _ = sale_keys(xml)
            cr.execute("""INSERT INTO jb_fel_log
                (company_id,test,kind,source,reference,journal_id,request_key,digest,auth,result,finished,amount_key,basket,actor,diagnostic)
                VALUES (%s,%s,'Emisión',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'Recuperación sin recertificar')""",
                (company,test,source,source,journal,key,digest,uid,xml,datetime.utcnow(),amount,basket,self.env.uid))
        posted = self.with_context(jb_recovery=(_RECOVERY, self.id))._post(soft=False)
        if posted.ids != self.ids or self.state != "posted" or self.journal_id.id != journal:
            raise Hold("No se pudo completar la contabilización.")
        check_dte(self, xml)
        self._fel_store_certified_xml(self, xml, request_key=key, apply_na=True)
        self.message_post(body="Contabilizado sin recertificar FEL. XML verificado con MegaPrint. UUID " + uid,
                          subtype_xmlid="mail.mt_note", attachments=[("DTE_verificado.xml", xml.encode())])
        return True
