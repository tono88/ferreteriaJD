"""Retire replaced pending credit notes without erasing fiscal evidence."""
from odoo import api, fields, models
from odoo.exceptions import UserError

from .pending_credit import SPECIAL_GROUP

_RETIRE = object()
_FIELDS = {"jb_retired_review_id", "jb_retired_at", "jb_retired_by"}
_MESSAGE = "Nota FEL retirada: solo se conserva para auditoría. No se puede modificar ni emitir."


class Move(models.Model):
    _inherit = "account.move"

    jb_retired_review_id = fields.Many2one(
        "jb.fel.review", string="Revisión FEL de retiro", readonly=True, copy=False,
        index=True, ondelete="restrict")
    jb_retired_at = fields.Datetime(string="Retirada el", readonly=True, copy=False)
    jb_retired_by = fields.Many2one("res.users", string="Retirada por", readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        if (any(_FIELDS.intersection(vals) for vals in vals_list)
                or any('default_' + name in self.env.context for name in _FIELDS)):
            raise UserError("El retiro FEL solo se realiza desde Coincidencias MegaPrint.")
        return super().create(vals_list)

    def _jb_check_retired(self):
        if any(self.mapped("jb_retired_review_id")):
            raise UserError(_MESSAGE)

    def write(self, vals):
        if self.env.context.get("jb_retire_guard") is not _RETIRE:
            if _FIELDS.intersection(vals):
                raise UserError("El retiro FEL solo se realiza desde Coincidencias MegaPrint.")
            if vals:
                self._jb_check_retired()
        return super().write(vals)

    def _post(self, soft=True):
        self._jb_check_retired()
        return super()._post(soft=soft)

    def action_post(self):
        self._jb_check_retired()
        return super().action_post()

    def copy(self, default=None):
        self._jb_check_retired()
        return super().copy(default)

    def unlink(self):
        self._jb_check_retired()
        return super().unlink()

    def button_cancel(self):
        self._jb_check_retired()
        return super().button_cancel()

    def button_draft(self):
        self._jb_check_retired()
        return super().button_draft()


class MoveLine(models.Model):
    _inherit = "account.move.line"

    @api.model_create_multi
    def create(self, vals_list):
        ids = [v["move_id"] for v in vals_list if v.get("move_id")]
        if self.env.context.get("default_move_id"):
            ids.append(self.env.context["default_move_id"])
        self.env["account.move"].browse(ids)._jb_check_retired()
        return super().create(vals_list)

    def write(self, vals):
        self.move_id._jb_check_retired()
        if vals.get("move_id"):
            self.env["account.move"].browse(vals["move_id"])._jb_check_retired()
        return super().write(vals)

    def unlink(self):
        self.move_id._jb_check_retired()
        return super().unlink()


class Review(models.Model):
    _inherit = "jb.fel.review"

    def action_retire_pending_nc(self):
        """One concrete, already-consumed review; never certify, delete or alter ledger."""
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group(SPECIAL_GROUP):
            raise UserError("Se requiere el permiso especial de excepciones FEL.")
        if not self.pending_nc or not self.consumed_at or not self.approved_by:
            raise UserError("Primero debe existir una excepción 016 utilizada.")
        if self.company_id not in self.env.companies:
            raise UserError("La revisión no pertenece a una empresa autorizada.")
        if not self.original.startswith("move/") or not self.original[5:].isdigit():
            raise UserError("Referencia original no válida.")
        old = self.env["account.move"].browse(int(self.original[5:])).exists()
        target = self.env["account.move"].browse(self.target_move_id).exists()
        if not old or not target or old == target:
            raise UserError("No se identificaron las dos notas.")
        old.check_access("write")
        target.check_access("read")
        # Lock the exact documents and ledger rows; a concurrent recovery either
        # precedes this check or leaves the original log available for review.
        cr = self.env.cr
        cr.execute("SELECT id FROM account_move WHERE id IN %s ORDER BY id FOR UPDATE", (tuple((old | target).ids),))
        (old | target).invalidate_recordset()
        if old.jb_retired_review_id == self:
            return self.env.ref("fel_megaprint_ferre.jb_retired_nc_action").read()[0]
        if (old.jb_retired_review_id or old.state != "draft" or target.state != "posted"
                or old.move_type != "out_refund" or target.move_type != "out_refund"
                or old.company_id != self.company_id or target.company_id != self.company_id
                or old.journal_id != self.journal_id or target.journal_id != self.journal_id
                or bool(self.company_id.pruebas_fel) != self.test
                or old.currency_id != target.currency_id or old.partner_id != target.partner_id
                or old.currency_id.compare_amounts(old.amount_total, target.amount_total)
                or old.firma_fel or old.jb_request or old.serie_fel or old.numero_fel
                or old.fel_annulled or target.fel_annulled
                or not target.firma_fel or target.jb_request != self.target_key
                or self.reference != "move/%s" % target.id):
            raise UserError("Las notas no cumplen las condiciones de retiro.")
        orig = old.factura_original_id or old.reversed_entry_id
        orig2 = target.factura_original_id or target.reversed_entry_id
        if (not orig or orig != orig2 or orig.company_id != self.company_id
                or orig.move_type != "out_invoice" or orig.state != "posted" or orig.fel_annulled
                or not orig.firma_fel or orig.firma_fel.strip().upper() != self.nc_origin
                or (old.factura_original_id and old.reversed_entry_id and old.factura_original_id != old.reversed_entry_id)
                or (target.factura_original_id and target.reversed_entry_id and target.factura_original_id != target.reversed_entry_id)):
            raise UserError("No coincide la factura original FEL.")
        cr.execute("""SELECT request_key, auth, result, finished, diagnostic, nc_origin,
                      amount_key, digest, reference, source, company_id, journal_id, test, kind
                      FROM jb_fel_log WHERE request_key IN %s ORDER BY request_key FOR UPDATE""",
                   ((self.previous_key, self.target_key),))
        rows = {row[0]: row[1:] for row in cr.fetchall()}
        prior, replacement = rows.get(self.previous_key), rows.get(self.target_key)
        meta = (self.company_id.id, self.journal_id.id, self.test, "Emisión")
        if (not prior or not replacement
                or prior[0] is not None or prior[1] is not None or prior[2] is not None
                or prior[3] != "Consulta XML · 016 · UUID"
                or prior[4] not in (None, self.nc_origin)
                or prior[5] not in (None, self.amount_key)
                or prior[7:9] != (self.original, self.original) or prior[9:] != meta
                or replacement[0] != target.firma_fel.strip().upper()
                or not replacement[1] or not replacement[2]
                or replacement[4:7] != (self.nc_origin, self.amount_key, self.signature)
                or replacement[7:9] != (self.reference, self.reference) or replacement[9:] != meta):
            raise UserError("La evidencia FEL cambió o no confirma la nota sustituta. No se retiró nada.")
        old.with_context(jb_retire_guard=_RETIRE, tracking_disable=True).write({
            "jb_retired_review_id": self.id,
            "jb_retired_at": fields.Datetime.now(),
            "jb_retired_by": self.env.uid,
        })
        return self.env.ref("fel_megaprint_ferre.jb_retired_nc_action").read()[0]

