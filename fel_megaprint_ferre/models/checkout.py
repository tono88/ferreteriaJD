"""Keep POS validation, invoice posting and subsequent PDF delivery separate."""
import logging
from time import monotonic
from odoo import api, fields, models
from odoo.exceptions import UserError


class Journal(models.Model):
    _inherit = "account.journal"

    jb_fast_pos = fields.Boolean(
        string="POS FEL · PDF después del cobro",
        compute="_jb_read_fast", inverse="_jb_write_fast",
        help="En pruebas siempre se activa. Genera el PDF al descargarlo después de sincronizar. Omite el envío automático "
             "del POS. Si necesita correo, envíe la factura publicada desde Facturación.")

    def _jb_read_fast(self):
        params = self.env["ir.config_parameter"].sudo()
        for journal in self:
            journal.jb_fast_pos = params.get_param("jb.fel.fast_pos.%s" % journal.id) == "1"

    def _jb_write_fast(self):
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Se requiere un responsable de contabilidad.")
        for journal in self:
            self.env["ir.config_parameter"].sudo().set_param(
                "jb.fel.fast_pos.%s" % journal.id, "1" if journal.jb_fast_pos else False)


class Config(models.Model):
    _inherit = "pos.config"

    jb_fel_enabled = fields.Boolean(compute="_compute_jb_fel")
    jb_fel_fast = fields.Boolean(compute="_compute_jb_fel")
    jb_fel_test = fields.Boolean(compute="_compute_jb_fel")

    @api.depends("invoice_journal_id.generar_fel", "invoice_journal_id.jb_fast_pos",
                 "company_id.certificador_fel", "company_id.pruebas_fel")
    def _compute_jb_fel(self):
        for config in self:
            company = config.company_id
            journal = config.invoice_journal_id
            config.jb_fel_enabled = journal.generar_fel and company.certificador_fel in (False, "megaprint")
            config.jb_fel_test = config.jb_fel_enabled and company.pruebas_fel
            config.jb_fel_fast = config.jb_fel_enabled and (company.pruebas_fel or journal.jb_fast_pos)


class Order(models.Model):
    _inherit = "pos.order"

    def _get_valid_session(self, order):
        # Odoo may redirect a late offline ticket to another open session.
        # Never reassign a pre-cutover ticket to a session with a new identity.
        session = self.env["pos.session"].browse(order["session_id"])
        if session.config_id.jb_fel_enabled:
            self.env.cr.execute("SELECT last_session FROM jb_fel_cutover")
            if session.id <= self.env.cr.fetchone()[0]:
                raise UserError("Ticket de una sesión anterior cerrada. Conserve el pedido y concilie sin cobrar otra vez.")
        return super()._get_valid_session(order)

    @api.model
    def sync_from_ui(self, orders):
        # A second browser or cashier can reach the server before the first
        # transaction commits. Reject concurrent work before stock and payments.
        started = monotonic()
        measure = False
        seen = set()
        for order in orders:
            if order.get("state") in ("draft", "cancel"):
                continue
            session = self.env["pos.session"].browse(order.get("session_id")).exists()
            if not session:
                raise UserError("No se encontró la sesión. Conserve el pedido y revise la caja.")
            config = session.config_id
            measure = measure or config.jb_fel_test
            uid, ref = order.get("uuid"), order.get("name")
            if uid:
                # R13.9: Odoo 18 guarda el pedido sin pagar como borrador con nombre "/".
                # Al reintentar, el POS envía "/" y la referencia real está en pos_reference,
                # que es la que usa la bitácora. Sin esto el reintento se rechazaba siempre.
                saved = self.sudo().search([("uuid", "=", uid), ("company_id", "=", session.company_id.id)], limit=1)
                if saved.pos_reference:
                    ref = saved.pos_reference
            if not config.jb_fel_enabled and not uid:
                continue
            if not uid or not ref:
                raise UserError("Falta el identificador del ticket. No repita el cobro.")
            company = session.company_id.id
            keys = ("pos/" + uid, "ticket/" + ref)
            for key in keys:
                if key in seen:
                    raise UserError("Ticket repetido en el mismo envío. Revise los pedidos pendientes.")
                seen.add(key)
                self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                                    ("jb-sync/%s/%s" % (company, key),))
                if not self.env.cr.fetchone()[0]:
                    raise UserError("Ticket %s en proceso. No vuelva a cobrar ni cree otra orden." % ref)
            with self.env.registry.cursor() as cr:
                cr.execute("""SELECT source, reference, journal_id, test FROM jb_fel_log
                    WHERE company_id=%s AND kind='Emisión' AND (source=%s OR reference=%s)""",
                           (company, *keys))
                attempts = cr.fetchall()
            if attempts and self.search_count([("uuid", "=", uid), ("company_id", "=", company),
                                                ("state", "in", ["paid", "done", "invoiced"])]):
                # Core returns the saved order unchanged on an exact UUID replay.
                continue
            if attempts and (not order.get("to_invoice") or not config.jb_fel_enabled or
                             any(row[0] != keys[0] or row[2:] != (config.invoice_journal_id.id,
                                 config.jb_fel_test) or (row[1].startswith("ticket/") and row[1] != keys[1])
                                 for row in attempts)):
                raise UserError("El ticket %s ya tiene un intento FEL. Mantenga el pedido, diario y facturación originales." % ref)
            if config.jb_fel_enabled and order.get("to_invoice"):
                if not self.env["res.partner"].browse(order.get("partner_id")).exists():
                    raise UserError("Seleccione un cliente vigente antes de facturar.")
        checked = monotonic()
        result = super().sync_from_ui(orders)
        if measure:
            logging.getLogger(__name__).info(
                "FEL QA controles_pos=%.0f sincronizacion_odoo=%.0f ms",
                1000 * (checked - started), 1000 * (monotonic() - checked))
        return result

    def _generate_pos_order_invoice(self):
        if len(self) == 1 and self.config_id.jb_fel_fast:
            # Odoo 18 generates and sends synchronously unless generate_pdf=False.
            return super(Order, self.with_context(generate_pdf=False))._generate_pos_order_invoice()
        return super()._generate_pos_order_invoice()


class Move(models.Model):
    _inherit = "account.move"

    def action_invoice_download_pdf(self):
        self.check_access("read")
        for move in self:
            if (move.jb_request and move.state == "posted" and not move.fel_annulled
                    and not move.invoice_pdf_report_id and move.sudo().pos_order_ids):
                self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                                    ("jb-pdf/%s" % move.id,))
                if not self.env.cr.fetchone()[0]:
                    raise UserError("PDF en preparación. La factura ya está registrada. No repita la venta.")
                self.env["account.move.send"].with_context(jb_pos_pdf=True)._generate_and_send_invoices(
                    move, sending_methods=["manual"], invoice_edi_format=False, extra_edis={})
                if not move.invoice_pdf_report_id:
                    raise UserError("PDF pendiente. Descargue la factura desde Facturación sin repetir el cobro.")
        return super().action_invoice_download_pdf()


class PrepareTransport(models.Model):
    _inherit = "pos.config"

    def jb_prepare_transport(self):
        from .engine import check_environment, prepare_transport, Hold
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group("point_of_sale.group_pos_user"):
            return False
        if self.company_id not in self.env.companies or not self.jb_fel_fast:
            return False
        if not self.current_session_id or self.current_session_id.state != "opened":
            return False
        db = self.env.cr.dbname
        try:
            check_environment(db, self.jb_fel_test,
                              self.env["ir.config_parameter"].sudo().get_param("jb.fel.live_db"))
        except Hold:
            return False
        return prepare_transport(db, self.invoice_journal_id.id, self.jb_fel_test)
