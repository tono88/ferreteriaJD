import base64
import logging
import re
from lxml import etree
from odoo import models, fields
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountInvoice(models.Model):
    _inherit = "account.move"

    pdf_fel = fields.Binary('PDF FEL', copy=False)
    name_pdf_fel = fields.Char('Nombre archivo PDF FEL', default='fel.pdf', size=32)

    # ---------------------------------------------------------------------
    # Helpers robustos para leer/aplicar Serie/Número del XML certificado
    # ---------------------------------------------------------------------

    def _fel_parse_na(self, xml_text):
        """
        Devuelve dict {'firma': <uuid>, 'serie': <serie>, 'numero': <numero>}
        ó None si no encuentra el nodo NumeroAutorizacion.
        """
        try:
            ns = {'dte': 'http://www.sat.gob.gt/dte/fel/0.2.0'}
            root = etree.XML(xml_text.encode('utf-8'))

            # 1) con namespace
            nodes = root.xpath('.//dte:NumeroAutorizacion', namespaces=ns)
            if not nodes:
                # 2) sin namespace (algunos certificadores lo devuelven “plano”)
                nodes = root.xpath('.//NumeroAutorizacion')

            if not nodes:
                return None

            na = nodes[0]
            # Atributos pueden venir “Serie/Numero” o “serie/numero”
            serie = na.get('Serie') or na.get('serie') or ''
            numero = na.get('Numero') or na.get('numero') or ''
            firma = (na.text or '').strip()

            # sanea
            serie = serie.strip() if isinstance(serie, str) else str(serie or '')
            numero = str(numero).strip()
            firma = firma.strip()

            return {'firma': firma, 'serie': serie, 'numero': numero}
        except Exception as e:
            _logger.warning("[MEGAPRINT] _fel_parse_na fallo: %s", e)
            return None

    def _fel_apply_na(self, move, na, *, extra=None):
        """
        Aplica firma/serie/numero a la factura y renombra name=SERIE-NUMERO.
        """
        vals = dict(extra or {})
        if na.get('firma') and not getattr(move, 'firma_fel', False):
            vals['firma_fel'] = na['firma']
        if na.get('serie'):
            vals['serie_fel'] = na['serie']
        if na.get('numero'):
            vals['numero_fel'] = na['numero']

        if vals:
            move.write(vals)

        # Renombrar a SERIE-NUMERO si procede (y si no tiene nombre definitivo)
        if na.get('serie') and na.get('numero'):
            if not move.name or move.name == "/" or move.name.startswith("PEND-"):
                move.name = f"{na['serie']}-{na['numero']}"

    def _fel_safe_filename_base(self, factura):
        value = factura.name or "factura_%s" % factura.id
        value = value.replace("/", "_").replace("\\", "_")
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("_.") or "factura_%s" % factura.id

    def _fel_store_certified_xml(self, factura, xml_certificado_text, *, request_key=None, apply_na=False):
        if not xml_certificado_text:
            return False
        if isinstance(xml_certificado_text, bytes):
            xml_bytes = xml_certificado_text
            xml_text = xml_certificado_text.decode("utf-8")
        else:
            xml_text = str(xml_certificado_text)
            xml_bytes = xml_text.encode("utf-8")

        # Validate before replacing the stored document.
        na = self._fel_parse_na(xml_text)
        if not na or not na.get("firma") or not na.get("serie") or not na.get("numero"):
            raise UserError("El XML recuperado no contiene una autorización FEL completa.")

        vals = {}
        if "documento_xml_fel" in factura._fields:
            vals["documento_xml_fel"] = base64.b64encode(xml_bytes)
        if "documento_xml_fel_name" in factura._fields:
            vals["documento_xml_fel_name"] = "%s_fel_cert.xml" % self._fel_safe_filename_base(factura)[:18]
        if request_key:
            vals["jb_request"] = request_key
        if apply_na:
            self._fel_apply_na(factura, na, extra=vals)
        elif vals:
            factura.write(vals)
        _logger.info(
            "[MEGAPRINT] XML certificado almacenado move_id=%s serie=%s numero=%s",
            factura.id, na.get("serie"), na.get("numero"),
        )
        return True


class AccountJournal(models.Model):
    _inherit = "account.journal"

    usuario_fel = fields.Char('Usuario FEL', copy=False)
    clave_fel = fields.Char('Clave FEL', copy=False)
    codigo_establecimiento_fel = fields.Char('Codigo Establecimiento FEL', copy=False)
    tipo_documento_fel = fields.Selection([
        ('FACT', 'FACT'), ('FCAM', 'FCAM'), ('FPEQ', 'FPEQ'), ('FCAP', 'FCAP'),
        ('FESP', 'FESP'), ('NABN', 'NABN'), ('RDON', 'RDON'), ('RECI', 'RECI'),
        ('NDEB', 'NDEB'), ('NCRE', 'NCRE')
    ], 'Tipo de Documento FEL', copy=False)


class ResCompany(models.Model):
    _inherit = "res.company"

    frases_fel = fields.Text('Frases FEL')
    adenda_fel = fields.Text('Adenda FEL')
    pruebas_fel = fields.Boolean('Modo de Pruebas FEL')
