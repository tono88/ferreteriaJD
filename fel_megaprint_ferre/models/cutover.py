"""One-time admission of empty, never opened POS sessions at FEL cutover."""
from odoo import models
from odoo.exceptions import UserError


EMPTY = """
 s.state='opening_control' AND s.start_at IS NULL AND s.stop_at IS NULL
 AND s.move_id IS NULL AND NOT coalesce(s.rescue,false)
 AND coalesce(s.cash_register_balance_end_real,0)=0
 AND NOT EXISTS (SELECT 1 FROM pos_order o WHERE o.session_id=s.id)
 AND NOT EXISTS (SELECT 1 FROM account_bank_statement_line b WHERE b.pos_session_id=s.id)
"""


def install_snapshot(cr, initial):
    cr.execute("""CREATE TABLE IF NOT EXISTS jb_fel_empty_session (
        session_id integer PRIMARY KEY, config_id integer NOT NULL, company_id integer NOT NULL,
        journal_id integer NOT NULL, last_order integer NOT NULL, opening_balance numeric,
        captured timestamp NOT NULL, approved timestamp, approved_by text, opened timestamp)""")
    if not initial:
        return
    # Never infer prior eligibility from a later upgrade or an old R13 cutoff.
    cr.execute("""INSERT INTO jb_fel_empty_session
        (session_id,config_id,company_id,journal_id,last_order,opening_balance,captured)
        SELECT s.id,c.id,c.company_id,c.invoice_journal_id,
               (SELECT coalesce(max(id),0) FROM pos_order),s.cash_register_balance_start,
               clock_timestamp() AT TIME ZONE 'UTC'
        FROM pos_session s JOIN pos_config c ON c.id=s.config_id
        JOIN account_journal j ON j.id=c.invoice_journal_id AND j.company_id=c.company_id
        WHERE j.generar_fel AND s.id <= (SELECT last_session FROM jb_fel_cutover) AND """ + EMPTY)


class Session(models.Model):
    _inherit = 'pos.session'

    def set_opening_control(self, cashbox_value, notes):
        self.ensure_one()
        cr = self.env.cr
        cr.execute("SELECT session_id FROM jb_fel_empty_session WHERE session_id=%s", (self.id,))
        if not cr.fetchone():
            cr.execute("SELECT last_session FROM jb_fel_cutover")
            if self.id <= cr.fetchone()[0] and self.config_id.jb_fel_enabled:
                raise UserError("Sesión anterior al corte FEL sin habilitación. Consulte a Contabilidad.")
            return super().set_opening_control(cashbox_value, notes)
        cr.execute("""SELECT e.session_id FROM jb_fel_empty_session e
            JOIN pos_session s ON s.id=e.session_id JOIN pos_config c ON c.id=s.config_id
            WHERE e.session_id=%s AND e.approved IS NOT NULL AND e.opened IS NULL
            AND (e.config_id,e.company_id,e.journal_id)=(c.id,c.company_id,c.invoice_journal_id)
            AND s.cash_register_balance_start IS NOT DISTINCT FROM e.opening_balance
            AND """ + EMPTY + " FOR UPDATE OF e,s SKIP LOCKED", (self.id,))
        if not cr.fetchone() or not self.config_id.jb_fel_enabled:
            raise UserError("Apertura FEL pendiente de revisión, modificada o en proceso. No cobre.")
        result = super().set_opening_control(cashbox_value, notes)
        if self.state != 'opened' or not self.start_at:
            raise UserError("Odoo no confirmó la apertura de caja.")
        cr.execute("""UPDATE jb_fel_empty_session SET opened=%s
            WHERE session_id=%s AND approved IS NOT NULL AND opened IS NULL
            AND date_trunc('second', approved)<=%s""",(self.start_at,self.id,self.start_at))
        if cr.rowcount != 1:
            raise UserError("No se pudo validar la hora de apertura FEL.")
        return result

    def _jb_validate_opening(self, order, move):
        self.ensure_one()
        self.env.cr.execute("""SELECT last_order,opened FROM jb_fel_empty_session
            WHERE session_id=%s AND config_id=%s AND company_id=%s AND journal_id=%s
            AND approved IS NOT NULL AND opened IS NOT NULL""",
            (self.id,self.config_id.id,move.company_id.id,move.journal_id.id))
        row = self.env.cr.fetchone()
        if (not row or self.state != 'opened' or self.rescue or self.stop_at
                or self.start_at != row[1] or self.company_id != move.company_id
                or self.config_id.invoice_journal_id != move.journal_id
                or order.company_id != move.company_id or order.id <= row[0]
                or not order.date_order or order.date_order < row[1]
                or not order.create_date or order.create_date < row[1]):
            raise UserError("Sesión o ticket anterior al cambio FEL. Conciliar antes de emitir.")

    def _jb_approve_empty(self, expected_ids, offline_checked=False):
        """Odoo shell only, after the administrator has checked every terminal."""
        if not self.env.is_superuser() or offline_checked is not True or not expected_ids:
            raise UserError("Requiere administrador y comprobación de tickets sin sincronizar.")
        cr = self.env.cr
        from .operations import LEGACY
        if self.env['ir.module.module'].search_count([
                ('name','in',LEGACY), ('state','in',['installed','to upgrade','to remove','to install'])]):
            raise UserError("Complete el retiro de los parches FEL primero.")
        cr.execute("""SELECT s.id FROM pos_session s JOIN pos_config c ON c.id=s.config_id
            JOIN account_journal j ON j.id=c.invoice_journal_id
            WHERE s.state<>'closed' AND j.generar_fel
            AND s.id<=(SELECT last_session FROM jb_fel_cutover) ORDER BY s.id""")
        if [r[0] for r in cr.fetchall()] != sorted(expected_ids):
            raise UserError("Las sesiones activas no coinciden con la lista revisada.")
        with cr.savepoint():
            cr.execute("""UPDATE jb_fel_empty_session e SET approved=clock_timestamp() AT TIME ZONE 'UTC',
                approved_by=current_user FROM pos_session s JOIN pos_config c ON c.id=s.config_id
                WHERE e.session_id=s.id AND e.session_id=ANY(%s) AND e.opened IS NULL
                AND (e.config_id,e.company_id,e.journal_id)=(c.id,c.company_id,c.invoice_journal_id)
                AND s.cash_register_balance_start IS NOT DISTINCT FROM e.opening_balance
                AND e.approved IS NULL AND """ + EMPTY + " RETURNING e.session_id", (list(expected_ids),))
            ids = sorted(r[0] for r in cr.fetchall())
            if ids != sorted(expected_ids):
                raise UserError("Revisión incompleta. No se modificaron habilitaciones.")
        return ids
