"""Narrow opt-in for a distinct NCRE after an unresolved 016 XML lookup."""
from decimal import Decimal
from odoo.exceptions import UserError

SPECIAL_GROUP = "fel_megaprint_ferre.group_pending_credit_override"


class PendingCreditApproval(UserError):
    def __init__(self, review_id, previous):
        self.review_id = review_id
        super().__init__(f"Nota pendiente ({previous}) con consulta XML 016. Podría existir una nota fiscal previa. "
                         "Consulte Seguimiento MegaPrint. Solo un usuario con permiso especial "
                         "puede aceptar el riesgo y autorizar una nueva nota en Coincidencias MegaPrint.")


def eligible_pending(cr, company, test, journal, prior, origin, amount, lock=False):
    """No known authorization, same original, same amount, exactly one replacement per chain."""
    if not origin or not amount or not amount.startswith("NCRE/"):
        return False
    total = Decimal(amount.rsplit("/",1)[-1])
    cr.execute("""SELECT l.id FROM jb_fel_log l
        JOIN account_move old ON l.reference='move/' || CAST(old.id AS text) AND l.source=l.reference
        JOIN account_move orig ON orig.id=COALESCE(old.factura_original_id,old.reversed_entry_id)
        WHERE l.request_key=%s AND l.company_id=%s AND l.test=%s AND l.journal_id=%s
          AND l.kind='Emisión' AND l.auth IS NULL AND l.result IS NULL AND l.finished IS NULL
          AND l.diagnostic='Consulta XML · 016 · UUID'
          AND (l.nc_origin IS NULL OR l.nc_origin=%s)
          AND (l.amount_key IS NULL OR l.amount_key=%s)
          AND NOT EXISTS (SELECT 1 FROM account_move m WHERE m.jb_request=l.request_key)
          AND old.company_id=l.company_id AND old.journal_id=l.journal_id
          AND old.move_type='out_refund' AND old.state='draft'
          AND old.amount_total=%s AND coalesce(old.firma_fel,'')=''
          AND (old.reversed_entry_id IS NULL OR old.reversed_entry_id=orig.id)
          AND (old.factura_original_id IS NULL OR old.factura_original_id=orig.id)
          AND orig.company_id=l.company_id AND orig.state='posted' AND orig.move_type='out_invoice'
          AND upper(trim(orig.firma_fel))=%s AND orig.fel_annulled IS NOT TRUE
          AND NOT EXISTS (SELECT 1 FROM jb_fel_review r WHERE r.pending_nc IS TRUE
            AND r.consumed_at IS NOT NULL AND (r.previous_key=l.request_key OR r.target_key=l.request_key))
          """ + (" FOR UPDATE OF l" if lock else ""),
        (prior, company, test, journal, origin, amount, total, origin))
    return bool(cr.fetchone())
