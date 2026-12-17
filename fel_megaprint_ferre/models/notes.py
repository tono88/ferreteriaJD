# -*- coding: utf-8 -*-
import base64
from datetime import datetime, time

import pytz
from lxml import etree

from odoo import _, fields, models
from odoo.exceptions import UserError
from .credit_source import apply_original
from .engine import Hold
DTE_ANNUL_NS = "http://www.sat.gob.gt/dte/fel/0.1.0"


class AccountMove(models.Model):
    _inherit = "account.move"

    def _ferreteria_fel_original_move(self):
        self.ensure_one()
        return self.factura_original_id or self.reversed_entry_id

    def dte_documento(self):
        """Bridge Odoo 18's reversal link to the legacy FEL reference field."""
        for move in self:
            if move.move_type != "out_refund":
                continue
            original = move._ferreteria_fel_original_move()
            if not original:
                raise UserError(_("La nota de crédito FEL no tiene factura de origen."))
            if not original.firma_fel or not original.serie_fel or not original.numero_fel:
                raise UserError(_("La factura de origen no posee una certificación FEL completa."))
            if not move.motivo_fel or not move.motivo_fel.strip() or move.motivo_fel.strip() == "-":
                raise UserError(_("Indique un motivo real para la nota de crédito FEL."))
            if not move.factura_original_id:
                move.factura_original_id = original
        tree = super().dte_documento()
        if self.move_type != "out_refund" or self.company_id.certificador_fel not in (False, "", "megaprint"):
            return tree
        if (original.company_id != self.company_id or original.state != "posted"
                or original.move_type != "out_invoice" or original.fel_annulled
                or (self.reversed_entry_id and self.reversed_entry_id != original)
                or original.partner_id != self.partner_id):
            raise UserError(_("Revise empresa, cliente, estado y vínculo con la factura original."))
        source = original.with_context(bin_size=False, bin_size_documento_xml_fel=False,
                                       bin_size_resultado_xml_fel=False)
        try:
            return apply_original(tree, (source.documento_xml_fel, source.resultado_xml_fel),
                                  source.firma_fel, source.serie_fel, source.numero_fel)
        except Hold as exc:
            raise UserError(_("Nota de crédito detenida antes de enviar. %s") % str(exc)) from None
        except (TypeError, ValueError, etree.XMLSyntaxError):
            raise UserError(_("Verifique el XML certificado de la factura original.")) from None

    def _ferreteria_fel_original_xml_root(self):
        self.ensure_one()
        for field_name in ("resultado_xml_fel", "documento_xml_fel"):
            payload = getattr(self, field_name, False)
            if not payload:
                continue
            try:
                raw = base64.b64decode(payload)
                root = etree.fromstring(raw)
                if (
                    root is not None
                    and root.xpath("//*[local-name()='DatosGenerales']")
                    and root.xpath("//*[local-name()='Emisor']")
                    and root.xpath("//*[local-name()='Receptor']")
                ):
                    return root
            except Exception:
                continue
        return None

    def _ferreteria_fel_original_values(self):
        self.ensure_one()
        root = self._ferreteria_fel_original_xml_root()
        if root is not None:
            emission = root.xpath("string(//*[local-name()='DatosGenerales'][1]/@FechaHoraEmision)")
            issuer = root.xpath("string(//*[local-name()='Emisor'][1]/@NITEmisor)")
            receiver = root.xpath("string(//*[local-name()='Receptor'][1]/@IDReceptor)")
        else:
            emission = issuer = receiver = ""

        issuer = issuer or (self.company_id.vat or "").replace("-", "")
        receiver = receiver or (
            self.partner_id.nit_facturacion_fel
            or self.partner_id.vat
            or "CF"
        ).replace("-", "")

        if not emission:
            invoice_date = self.invoice_date or fields.Date.context_today(self)
            company_tz = self.env.context.get("tz") or self.env.user.tz or "America/Guatemala"
            timezone = pytz.timezone(company_tz)
            emission = timezone.localize(datetime.combine(invoice_date, time.min)).isoformat(timespec="seconds")
        return emission, issuer, receiver

    def dte_anulacion(self):
        """Build an annulment with exact certified identifiers and real local time."""
        self.ensure_one()
        if not self.firma_fel:
            raise UserError(_("La factura no posee autorización FEL para anular."))
        if not self.motivo_fel or not self.motivo_fel.strip() or self.motivo_fel.strip() == "-":
            raise UserError(_("Indique un motivo real para la anulación FEL."))

        emission, issuer, receiver = self._ferreteria_fel_original_values()
        if not issuer or not receiver:
            raise UserError(_("No fue posible determinar el emisor o receptor del DTE original."))

        local_tz_name = self.env.context.get("tz") or self.env.user.tz or "America/Guatemala"
        local_tz = pytz.timezone(local_tz_name)
        now_utc = pytz.utc.localize(fields.Datetime.now())
        annulled_at = now_utc.astimezone(local_tz).isoformat(timespec="seconds")

        nsmap = {
            "ds": "http://www.w3.org/2000/09/xmldsig#",
            "dte": DTE_ANNUL_NS,
        }
        dte_ns = "{%s}" % DTE_ANNUL_NS
        root = etree.Element(dte_ns + "GTAnulacionDocumento", Version="0.1", nsmap=nsmap)
        sat = etree.SubElement(root, dte_ns + "SAT")
        annulment = etree.SubElement(sat, dte_ns + "AnulacionDTE", ID="DatosCertificados")
        etree.SubElement(
            annulment,
            dte_ns + "DatosGenerales",
            ID="DatosAnulacion",
            NumeroDocumentoAAnular=self.firma_fel,
            NITEmisor=issuer,
            IDReceptor=receiver,
            FechaEmisionDocumentoAnular=emission,
            FechaHoraAnulacion=annulled_at,
            MotivoAnulacion=self.motivo_fel.strip(),
        )
        return root
