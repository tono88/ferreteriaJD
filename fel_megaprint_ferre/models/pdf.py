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
                params = {"uuid": move.firma_fel}
                for attempt in range(2):
                    reply = api.call("retornarPDF", "RetornaPDFRequest", **params)
                    payload = value(reply, "pdf") or value(reply, "PDF")
                    if payload and base64.b64decode(payload).startswith(b"%PDF-"):
                        move.write({"pdf_fel": payload, "name_pdf_fel": "DTE_%s.pdf" % move.id})
                        break
                    if not attempt:
                        params["xml_dte"] = api.download(move.firma_fel)
                else:
                    raise Hold()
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
