import base64
from lxml import etree
import requests
from odoo import fields, models
from odoo.exceptions import UserError
from .engine import Client, Hold, value


class AccountMove(models.Model):
    _inherit = "account.move"

    fel_annulled = fields.Boolean(string="Anulada FEL", copy=False, tracking=True, readonly=True)

    def write(self, vals):
        if "fel_annulled" in vals and not vals["fel_annulled"] and any(self.mapped("fel_annulled")):
            raise UserError("No se puede desmarcar una anulación FEL.")
        return super().write(vals)

    def _jb_annul_record(self, key):
        with self.env.registry.cursor() as cr:
            cr.execute("""SELECT auth,signed_annul,reply_annul FROM jb_fel_log
                        WHERE request_key=%s AND company_id=%s AND test=%s AND kind='Anulación'
                        AND journal_id=%s AND source=%s AND auth IS NOT NULL""",
                       (key,self.company_id.id,bool(self.company_id.pruebas_fel),self.journal_id.id,
                        "anular/" + self.firma_fel.upper()))
            return cr.fetchone()

    def _jb_fetch_pdf(self, api, uid, signed=None, annul=False):
        import uuid
        for mode in (0, 1):
            try:
                params = {"uuid": str(uuid.UUID(uid)).upper()}
                if mode:
                    if annul and not signed:
                        break
                    params["xml_dte"] = signed or api.download(uid)
                reply = api.call("retornarPDF", "RetornaPDFRequest", **params)
                echoed = value(reply, "uuid")
                if echoed and echoed.upper() != uid.upper():
                    raise Hold("El PDF corresponde a otro UUID.")
                payload = value(reply, "pdf") or value(reply, "PDF")
                data = base64.b64decode("".join(payload.split()), validate=True)
                if data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]:
                    filename = ("Anulacion_" if annul else "DTE_") + params["uuid"][:18] + ".pdf"
                    self.write({"pdf_fel": base64.b64encode(data), "name_pdf_fel": filename})
                    self._jb_note("PDF FEL actualizado desde MegaPrint.", attachments=[(filename, data)])
                    return True
            except (Hold, ValueError, etree.XMLSyntaxError):
                continue
        return False

    def _jb_annul_evidence(self, key, auth, api):
        row = self._jb_annul_record(key)
        if not row or row[0] != auth:
            raise UserError("Anulación confirmada. Revise la bitácora antes de cancelar localmente.")
        files = [("fel_anulacion_%s_%s.xml" % (part, auth), content.encode())
                 for part, content in zip(("firmada", "respuesta"), row[1:]) if content]
        if files:
            self._jb_note("Evidencia de anulación FEL " + auth, attachments=files)
        # Remote acceptance is durable. Optional PDF failures must never undo it.
        try:
            with self.env.cr.savepoint():
                if self._jb_fetch_pdf(api(), auth, row[1], True):
                    return
        except Exception:
            import logging
            logging.getLogger(__name__).warning("FEL: PDF de anulación pendiente %s", key)
        self._jb_note("Anulación aceptada. PDF de anulación pendiente. Use Actualizar PDF FEL. "
                      "El PDF anterior no acredita la anulación.")

    def action_refresh_fel_pdf_megaprint(self):
        self.check_access("write")
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Se requiere un responsable de contabilidad.")
        for move in self:
            move._jb_environment()
            j = move.journal_id
            if not move.firma_fel or not j.usuario_fel or not j.clave_fel:
                raise UserError("Se requiere autorización FEL y credenciales del diario.")
            try:
                api = Client(move.company_id.pruebas_fel, j.usuario_fel, j.clave_fel)
                row = move._jb_annul_record(move.jb_annul_request) if move.jb_annul_request else None
                if row and move._jb_fetch_pdf(api, row[0], row[1], True):
                    continue
                if move.fel_annulled and not row:
                    # Legacy chatter may be edited. Require a stored response attachment.
                    from .engine import parse
                    files = self.env["ir.attachment"].search([
                        ("res_model", "=", "account.move"), ("res_id", "=", move.id),
                        ("name", "=", "fel_anulacion_respuesta_%s.xml" % move.firma_fel)])
                    if len(files) == 1:
                        uid = value(parse(files.raw), "uuid")
                        if uid and move._jb_fetch_pdf(api, uid, annul=True):
                            continue
                if not move._jb_fetch_pdf(api, move.firma_fel):
                    raise Hold()
                if move.fel_annulled:
                    move._jb_note("Se recuperó el PDF del UUID original. Compruebe la constancia de anulación.")
            except (Hold, requests.RequestException, ValueError, etree.XMLSyntaxError):
                raise UserError("No se obtuvo el PDF. No se modificó la certificación.") from None
        return True


class Report(models.Model):
    _inherit = "ir.actions.report"

    def _get_report_url(self, layout=None):
        url = super()._get_report_url(layout=layout)
        if self.env.context.get("jb_pos_pdf") and url in (
                "http://localhost:8069", "http://localhost:8069/"):
            from odoo.tools import config
            params = self.env["ir.config_parameter"].sudo()
            if (not params.get_param("report.url") and config["http_port"] == 8069
                    and config["http_interface"] in ("", False, "0.0.0.0", "127.0.0.1")
                    and not config["proxy_mode"]):
                return url.replace("localhost", "127.0.0.1")
        return url

    def _prepare_html(self, html, report_model=False):
        # Only the JB footer's exact SAT URL and dimensions. Unknown layouts
        # continue to use the standard Odoo route.
        if isinstance(html, bytes) and b'/report/barcode/QR/' in html:
            import re
            from urllib.parse import unquote_plus

            def inline(match):
                url = unquote_plus(match[1].decode("ascii"))
                if not url.startswith("https://felpub.c.sat.gob.gt/verificador-web/publico/vistas/verificacionDte.jsf?"):
                    return match[0]
                try:
                    png = self.barcode("QR", url, width=120, height=120, humanreadable=0)
                    if png.startswith(b"\x89PNG"):
                        return b'src="data:image/png;base64,' + base64.b64encode(png) + b'"'
                except Exception:
                    import logging
                    logging.getLogger(__name__).warning("FEL QR usa la ruta normal de Odoo.")
                return match[0]

            html = re.sub(rb'\bsrc="/report/barcode/QR/([A-Za-z0-9%_.+~-]{1,1500})\?width=120&amp;height=120&amp;humanreadable=0"',
                          inline, html)
        return super()._prepare_html(html, report_model=report_model)
