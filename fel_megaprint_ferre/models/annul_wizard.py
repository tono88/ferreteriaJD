from odoo import fields, models
from odoo.exceptions import UserError


class AnnulWizard(models.TransientModel):
    _name = "jb.fel.annul.wizard"
    _description = "Motivo de anulación MegaPrint"

    move_id = fields.Many2one("account.move", required=True, readonly=True, ondelete="cascade")
    authorization = fields.Char(required=True, readonly=True)
    reason = fields.Char(string="Motivo de anulación")

    def write(self, vals):
        if {"move_id", "authorization"} & vals.keys():
            raise UserError("Abra nuevamente la factura para anular.")
        return super().write(vals)

    def action_confirm(self):
        self.ensure_one()
        self.check_access("write")
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Se requiere un responsable de contabilidad.")
        reason = (self.reason or "").strip()
        if not reason or reason == "-":
            raise UserError("Indique un motivo real para la anulación FEL.")
        move = self.move_id
        move.check_access("write")
        if (move.company_id not in self.env.companies or move.state != "posted"
                or move.fel_annulled or move.firma_fel != self.authorization):
            raise UserError("La factura cambió o no está vigente. Revise Seguimiento MegaPrint.")
        move.write({"motivo_fel": reason})
        move.action_annul_fel_megaprint()
        return {"type": "ir.actions.client", "tag": "reload"}
