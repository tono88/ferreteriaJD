import logging
from time import monotonic
from datetime import datetime, timedelta

from lxml import etree
import requests
from psycopg2 import IntegrityError

from odoo import fields, models
from odoo.exceptions import UserError

from .engine import credit_origin, diagnostic_label
from .clean import _sanitize_dte_xml
from .pending_credit import PendingCreditApproval, SPECIAL_GROUP, eligible_pending
from .engine import transaction_http, Client, Hold, Rejected, Confirm, execute, identity, validate, sale_keys, fingerprint, check_environment, parse, one

_logger = logging.getLogger(__name__)
_ANNUL = object()
_RECOVERY = object()

LEGACY = (
    'account_fel_megaprint_post_bypass_fixed_ferre', 'megaprint_fel_block_post_safe_ferre',
    'fel_megaprint_sanitize_v3_ferre', 'fel_megaprint_annul_patch_ferre',
    'ferreteria_fel_nc_annul_qa_fix_ferre', 'ferreteria_fel_nc_annul_qa_fix',
    'megaprint_fel_credentials_test_ferre',
)


class Journal:
    """No FK to uncommitted orders. Each registry cursor commits on clean exit."""
    def __init__(self, env, company, test, kind, source, reference, journal):
        self.registry = env.registry
        self.env = env
        self.pending_approval = None
        self.actor = env.uid
        self.nc_origin = None
        self.amount = self.basket = self.approval = self.buyer = None
        # R13.10. Venta similar en el POS: "cajero" = la confirma el cajero validando de nuevo
        # el mismo pedido; "no" = no se revisa; None = la autoriza Contabilidad (regla anterior).
        self.similar_pos = None
        self.ask_again = False
        self.meta = (company, test, kind, source, reference, journal)

    def lookup(self, key):
        with self.registry.cursor() as cr:
            cr.execute("SELECT digest, result FROM jb_fel_log WHERE request_key=%s", (key,))
            return cr.fetchone()

    def check_origin(self, key):
        company, test, kind, source, ref, journal = self.meta
        with self.registry.cursor() as cr:
            cr.execute("""SELECT request_key, test, journal_id, reference, digest, result FROM jb_fel_log
                WHERE company_id=%s AND kind=%s AND (source=%s OR reference=%s)""",
                       (company, kind, source, ref))
            rows = cr.fetchall()
            for row in rows:
                if row[:4] != (key, test, journal, ref):
                    raise Hold("Ya existe un intento con otro diario, ambiente o pedido. Revise Seguimiento MegaPrint.")

            return rows[0][4:] if rows else None

    def check_similar(self, key, xml, keys=None):
        company, test, kind, source, ref, journal = self.meta
        self.amount, self.basket, target, consumer = keys or sale_keys(xml, with_consumer=True)
        self.nc_origin = credit_origin(xml) if self.amount.startswith("NCRE/") else None
        try:
            self.buyer = (one(parse(xml), "Receptor").get("IDReceptor") or "").strip().upper() or None
        except Exception:
            self.buyer = None
        now = datetime.utcnow()
        pending_review = linked = None
        # R13.9. Un intento que MegaPrint rechazó, que nunca salió o que Contabilidad liberó no es
        # un documento posible: no bloquea otras ventas. Y un intento realmente incierto solo
        # bloquea la misma venta repetida en la misma caja (mismo diario y mismos productos),
        # no cualquier venta del mismo total en toda la empresa. Las notas de crédito no cambian.
        narrow, extra = ("", ()) if self.nc_origin else (
            " AND l.journal_id=%s AND (l.basket=%s OR l.basket IS NULL)", (journal, self.basket))
        with self.registry.cursor() as cr:
            cr.execute("""SELECT l.reference,l.request_key FROM jb_fel_log l
                WHERE l.company_id=%s AND l.test=%s AND l.kind=%s AND l.request_key<>%s
                  AND (((l.amount_key=%s OR l.amount_key IS NULL)
                          AND (l.nc_origin IS NULL OR l.nc_origin=%s))
                       OR l.nc_origin=%s)
                  AND NOT EXISTS (SELECT 1 FROM account_move m WHERE m.jb_request=l.request_key)
                  AND coalesce(l.outcome,'') NOT IN ('liberado','rechazado','sin_conexion')""" + narrow + """
                ORDER BY l.id LIMIT 2""",
                       (company, test, kind, key, self.amount, self.nc_origin, self.nc_origin) + extra)
            matches = cr.fetchall()
            if self.nc_origin:
                cr.execute("""SELECT 1 FROM jb_fel_review r JOIN jb_fel_log l ON l.request_key=r.previous_key
                    WHERE r.target_key=%s AND r.pending_nc IS TRUE AND r.consumed_at IS NULL
                    AND (l.auth IS NOT NULL OR l.result IS NOT NULL) LIMIT 1""", (key,))
                if cr.fetchone():
                    raise Hold("El intento anterior ya tiene respuesta fiscal. Conciliar antes de certificar.")
            if matches and self.nc_origin:
                prior = matches[0]
                # Unknown origins, multiple pending attempts, or known authorizations are not overridable.
                if (len(matches) != 1 or source != ref or not ref.startswith("move/")
                        or not ref[5:].isdigit()
                        or not eligible_pending(cr, company, test, journal, prior[1], self.nc_origin, self.amount)):
                    raise Hold("Nota pendiente o sin origen verificado (%s). Revise Seguimiento MegaPrint antes de aplicar el descuento." % prior[0])
                digest = fingerprint(xml)
                args = (prior[1], key, digest, journal, ref)
                cr.execute("""INSERT INTO jb_fel_review
                    (previous_key,target_key,signature,journal_id,reference,company_id,original,amount_key,
                     created,test,requested_by,pending_nc,nc_origin,target_move_id)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,TRUE,%s,%s)
                    ON CONFLICT DO NOTHING""",
                    args + (company, prior[0], self.amount, now, test, self.actor, self.nc_origin, int(ref[5:])))
                cr.execute("""SELECT id,approved_by,approved_at FROM jb_fel_review
                    WHERE previous_key=%s AND target_key=%s AND signature=%s AND journal_id=%s
                    AND reference=%s AND pending_nc IS TRUE AND consumed_at IS NULL""", args)
                review = cr.fetchone()
                if not review:
                    raise Hold("Ya se utilizó la autorización de esta nota. Conciliar la solicitud.")
                if (review[1] == self.actor and review[2] and review[2] >= now-timedelta(minutes=5)
                        and self.env.user.has_group(SPECIAL_GROUP)):
                    self.pending_approval = (review[0], prior[1])
                else:
                    # The row must commit before we return a popup to the browser.
                    pending_review = review[0]
            elif matches:
                raise Hold("Hay una emisión pendiente (%s). Conciliar el original en Seguimiento MegaPrint." % matches[0][0])
            else:
                pending_review = None
            if matches and self.nc_origin and self.pending_approval:
                pending_review = None
            if pending_review:
                pass
            elif consumer or (self.similar_pos == "no" and not self.nc_origin):
                return
            else:
                linked = self._check_linked(cr, key, target, now)
        if pending_review:
            raise PendingCreditApproval(pending_review, prior[0])
        if linked and self.ask_again:
            raise Confirm("Este cliente ya tiene una factura igual en esta caja (%s). Si es OTRA compra, "
                          "presione Validar de nuevo para facturarla. Si es la misma venta, ya está "
                          "facturada: no la repita." % linked.replace("ticket/", ""))
        if linked:
            raise Hold("Venta similar a %s. Si es otra compra, solicite revisión contable en Coincidencias MegaPrint." % linked)
    
    def _check_linked(self, cr, key, target, now):
        company, test, kind, source, ref, journal = self.meta
        # R13.9. "Venta similar" es la misma venta repetida: mismos productos y total, mismo
        # cliente (NIT/CUI) y misma caja (diario). Antes bastaban los productos, y se bloqueaban
        # ventas de otros clientes y de otras sucursales. Las notas de crédito no cambian.
        same, extra, limit = ("", (), 1) if self.nc_origin else (" AND l.journal_id=%s", (journal,), 20)
        cr.execute("""SELECT l.request_key,l.reference,l.result FROM jb_fel_log l
            JOIN account_move m ON m.jb_request=l.request_key
            WHERE l.company_id=%s AND l.test=%s AND l.kind=%s AND l.request_key<>%s
              AND NOT EXISTS (
                  SELECT 1 FROM jb_fel_log a
                  WHERE m.state='cancel' AND m.fel_annulled IS TRUE
                    AND m.company_id=l.company_id AND upper(m.firma_fel)=l.auth
                    AND a.request_key=m.jb_annul_request AND a.kind='Anulación'
                    AND a.company_id=l.company_id AND a.test=l.test
                    AND a.source='anular/' || l.auth AND a.reference=a.source
                    AND a.auth IS NOT NULL AND a.auth<>'' AND a.result=a.auth
                    AND a.finished IS NOT NULL AND length(a.reply_annul)>0)
              AND (l.nc_origin IS NULL OR l.nc_origin=%s) AND l.basket=%s AND (coalesce(l.finished,l.created)>=%s
                OR EXISTS (SELECT 1 FROM jb_fel_review r WHERE r.previous_key=l.request_key
                           AND r.target_key=%s AND r.consumed_at IS NULL))""" + same + """
            ORDER BY l.id DESC LIMIT %s""",
                   (company, test, kind, key, self.nc_origin, self.basket, now - timedelta(hours=24), key) + extra + (limit,))
        previous = next((row for row in cr.fetchall() if self.nc_origin or self._same_buyer(row[2])), None)
        if not previous:
            return
        args = (previous[0], key, target, journal, ref)
        own = self.similar_pos == "cajero" and not self.nc_origin
        seen = None
        if own:
            # ¿Ya se le mostró el aviso a la caja para este mismo pedido, con este mismo contenido?
            cr.execute("""SELECT id,created FROM jb_fel_review WHERE previous_key=%s AND target_key=%s
                AND signature=%s AND journal_id=%s AND reference=%s
                AND consumed_at IS NULL AND pending_nc IS NOT TRUE""", args)
            seen = cr.fetchone()
        cr.execute("""INSERT INTO jb_fel_review
            (previous_key,target_key,signature,journal_id,reference,company_id,original,amount_key,created,test,requested_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                   args + (company, previous[1], self.amount, now, test, self.actor))
        cr.execute("""SELECT id FROM jb_fel_review WHERE previous_key=%s AND target_key=%s
            AND signature=%s AND journal_id=%s AND reference=%s
            AND approved_at>=%s AND consumed_at IS NULL AND pending_nc IS NOT TRUE""", args + (now - timedelta(minutes=5),))
        approved = cr.fetchone()
        if approved:
            self.approval = approved[0]
            return
        if own:
            shown = seen and (datetime.fromisoformat(seen[1]) if isinstance(seen[1], str) else seen[1])
            if shown and now - shown <= timedelta(minutes=10):
                # Segunda validación del mismo pedido: el cajero confirma que es otra compra.
                # Queda registrado en Coincidencias MegaPrint con su usuario como responsable.
                cr.execute("""UPDATE jb_fel_review SET approved_at=%s, approved_by=%s
                    WHERE id=%s AND consumed_at IS NULL AND pending_nc IS NOT TRUE""", (now, self.actor, seen[0]))
                self.approval = seen[0]
                return
            if seen:
                cr.execute("UPDATE jb_fel_review SET created=%s WHERE id=%s", (now, seen[0]))
            self.ask_again = True
        return previous[1]

    def _same_buyer(self, certified):
        """False only when both receivers are readable and differ. Otherwise keep the block."""
        try:
            other = (one(parse(certified), "Receptor").get("IDReceptor") or "").strip().upper()
        except Exception:
            return True
        return not self.buyer or not other or other == self.buyer

    def _consume(self, cr, key, digest):
        if self.pending_approval:
            review_id, prior = self.pending_approval
            company, test, kind, source, ref, journal = self.meta
            if not self.env.user.has_group(SPECIAL_GROUP) or not eligible_pending(
                    cr, company, test, journal, prior, self.nc_origin, self.amount, lock=True):
                raise Hold("La solicitud anterior cambió. No se emitió la nota.")
            cr.execute("""UPDATE jb_fel_review SET consumed_at=%s WHERE id=%s AND previous_key=%s
                AND target_key=%s AND signature=%s AND pending_nc IS TRUE AND approved_by=%s
                AND consumed_at IS NULL AND approved_at>=%s""",
                (datetime.utcnow(), review_id, prior, key, digest, self.actor, datetime.utcnow()-timedelta(minutes=5)))
            if cr.rowcount != 1:
                raise Hold("Autorización agotada, vencida o documento modificado.")
        if self.approval:
            now = datetime.utcnow()
            cr.execute("""UPDATE jb_fel_review SET consumed_at=%s WHERE id=%s AND target_key=%s
                AND consumed_at IS NULL AND approved_at>=%s""",
                       (now, self.approval, key, now - timedelta(minutes=5)))
            if cr.rowcount != 1:
                raise Hold("Autorización agotada o vencida.")

    def reserve(self, key, digest):
        if self.meta[2] == "Emisión" and not self.basket:
            raise Hold("Falta verificar coincidencias.")
        try:
            with self.registry.cursor() as cr:
                self._consume(cr, key, digest)
                cr.execute("""INSERT INTO jb_fel_log
                    (request_key,digest,company_id,test,kind,source,reference,journal_id,amount_key,basket,actor,nc_origin)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                           (key, digest) + self.meta + (self.amount, self.basket, self.actor, self.nc_origin))
        except IntegrityError:
            raise Hold("Ya existe una operación para esta referencia. Conciliar.") from None

    def outcome(self, key, state):
        """How the last registration ended: rechazado, sin_conexion or NULL (unknown)."""
        try:
            with self.registry.cursor() as cr:
                cr.execute("UPDATE jb_fel_log SET outcome=%s WHERE request_key=%s AND auth IS NULL", (state, key))
        except Exception:
            _logger.warning("FEL: resultado del envío no registrado para %s", key)

    def may_resend(self, key, wait):
        """Simultaneous registrations of one id can each be certified. Only register again
        once the previous one is over: explicit answer, no connection, or `wait` elapsed."""
        with self.registry.cursor() as cr:
            cr.execute("""SELECT outcome, coalesce(sent_at, created) FROM jb_fel_log
                          WHERE request_key=%s AND auth IS NULL AND result IS NULL""", (key,))
            row = cr.fetchone()
        if not row:
            raise Hold("La solicitud ya no está pendiente. Revise Seguimiento MegaPrint.")
        if row[0] in ("rechazado", "sin_conexion", "liberado"):
            return
        sent = datetime.fromisoformat(row[1]) if isinstance(row[1], str) else row[1]
        remaining = wait - (datetime.utcnow() - sent).total_seconds() if sent else 0
        if remaining > 0:
            raise Hold("MegaPrint aún puede estar procesando el primer envío. Espere %d segundos "
                       "y valide de nuevo este mismo pedido." % (int(remaining) + 1))

    def release(self, key, note):
        """MegaPrint holds no document for this request: it stops blocking other sales.
        The row is kept. If the same order shows up again it is settled like any retry."""
        with self.registry.cursor() as cr:
            cr.execute("""UPDATE jb_fel_log SET outcome='liberado', diagnostic=%s, checked=%s
                WHERE request_key=%s AND auth IS NULL AND result IS NULL""",
                       (note[:200], datetime.utcnow(), key))
            if cr.rowcount != 1:
                raise Hold("La solicitud cambió de estado. Revise Seguimiento MegaPrint.")

    def resend(self, key, digest):
        """Same request id, new attempt. Commits before the HTTP call, like reserve()."""
        try:
            with self.registry.cursor() as cr:
                self._consume(cr, key, digest)
                cr.execute("""UPDATE jb_fel_log SET digest=%s, sent_at=%s, outcome=NULL,
                        amount_key=COALESCE(%s,amount_key), basket=COALESCE(%s,basket),
                        nc_origin=COALESCE(%s,nc_origin), actor=%s
                    WHERE request_key=%s AND auth IS NULL AND result IS NULL""",
                           (digest, datetime.utcnow(), self.amount, self.basket, self.nc_origin, self.actor, key))
                if cr.rowcount != 1:
                    raise Hold("La solicitud cambió de estado. Revise Seguimiento MegaPrint.")
        except IntegrityError:
            raise Hold("Ya existe una operación para esta referencia. Conciliar.") from None

    def diagnostic(self, key, message):
        # Only local status codes, never payloads or exception strings.
        try:
            with self.registry.cursor() as cr:
                cr.execute("UPDATE jb_fel_log SET diagnostic=%s,first_diagnostic=COALESCE(first_diagnostic,%s) WHERE request_key=%s AND auth IS NULL",
                           (message, message, key))
        except Exception:
            _logger.warning("FEL: diagnóstico no disponible para %s", key)

    def claim_query(self, key):
        with self.registry.cursor() as cr:
            cr.execute("""UPDATE jb_fel_log SET checked=now() AT TIME ZONE 'UTC'
                          WHERE request_key=%s AND auth IS NULL
                          AND (checked IS NULL OR checked < (now() AT TIME ZONE 'UTC') - interval '15 seconds')""", (key,))
            if not cr.rowcount:
                raise Hold("Espere 15 segundos antes de consultar nuevamente.")

    def finish(self, key, uid, result):
        # The signed and certified payload fingerprints have both been verified.
        keys = (self.amount, self.basket)
        if self.meta[2] == "Emisión" and not self.basket:
            keys = sale_keys(result)[:2]
        try:
            with self.registry.cursor() as cr:
                cr.execute("""UPDATE jb_fel_log SET auth=%s, result=%s, finished=%s, amount_key=%s, basket=%s, diagnostic=NULL
                              WHERE request_key=%s AND (auth IS NULL OR auth=%s)""",
                           (uid, result, datetime.utcnow()) + keys + (key, uid))
                if cr.rowcount != 1:
                    raise Hold("Conflicto de autorización.")
                if getattr(self, "annul_files", None):
                    cr.execute("UPDATE jb_fel_log SET signed_annul=%s,reply_annul=%s WHERE request_key=%s",
                               self.annul_files + (key,))
        except IntegrityError:
            raise Hold("La autorización ya está vinculada a otra operación.") from None


def client(journal, test, *, http=None):
    if bool(journal.company_id.pruebas_fel) != test:
        raise Hold("El ambiente del diario cambió.")
    if not journal.usuario_fel or not journal.clave_fel:
        raise Hold("Faltan credenciales del diario.")
    return Client(test, journal.usuario_fel, journal.clave_fel, http=http)


class Move(models.Model):
    _inherit = "account.move"

    jb_request = fields.Char(copy=False, readonly=True)
    jb_annul_request = fields.Char(copy=False, readonly=True)
    _sql_constraints = [
        ("jb_request_unique", "unique(jb_request)", "Solicitud FEL ya utilizada."),
        ("jb_annul_unique", "unique(jb_annul_request)", "Anulación ya vinculada."),
    ]

    def _jb_environment(self):
        self.ensure_one()
        try:
            check_environment(self.env.cr.dbname, self.company_id.pruebas_fel,
                              self.env["ir.config_parameter"].sudo().get_param("jb.fel.live_db"))
        except Hold as exc:
            raise UserError(str(exc)) from None

    def _jb_note(self, body, **kwargs):
        # The XML and the autonomous ledger are authoritative. Chatter is optional.
        try:
            with self.env.cr.savepoint():
                self.with_context(mail_notify_force_send=False).message_post(
                    body=body, subtype_xmlid="mail.mt_note", **kwargs)
        except (UserError, OSError):
            _logger.warning("FEL: nota interna omitida para factura %s", self.id)

    def _jb_protect(self, copying=False):
        if self.env.context.get("jb_annul_guard") is _ANNUL:
            return
        for move in self:
            if not copying and move.jb_request and move.firma_fel:
                raise UserError("Factura certificada. Use la anulación FEL o una nota de crédito según corresponda.")
            if move.state == "draft" and move.id and move.is_sale_document(include_receipts=True):
                origins = ["move/%s" % move.id] + [
                    "pos/" + o.uuid for o in move.sudo().pos_order_ids if o.uuid]
                with self.env.registry.cursor() as cr:
                    cr.execute("SELECT 1 FROM jb_fel_log WHERE source = ANY(%s) LIMIT 1", (origins,))
                    if cr.fetchone():
                        raise UserError("Hay una solicitud FEL previa. Conserve la factura original y revise Seguimiento MegaPrint.")

    def copy(self, default=None):
        self._jb_protect(copying=True)
        return super().copy(default)

    def unlink(self):
        self._jb_protect()
        return super().unlink()

    def button_draft(self):
        self._jb_protect()
        return super().button_draft()

    def button_cancel(self):
        self._jb_protect()
        return super().button_cancel()

    def _jb_source(self):
        self.ensure_one()
        orders = self.sudo().pos_order_ids
        self.env.cr.execute("SELECT last_move,last_session FROM jb_fel_cutover")
        last_move, last_session = self.env.cr.fetchone()
        if orders:
            if len(orders) != 1 or not orders.uuid or not orders.pos_reference:
                raise UserError("Se requiere un único pedido con UUID y referencia POS.")
            if self.id <= last_move:
                raise UserError("Sesión anterior al cambio FEL. Conciliar antes de emitir.")
            if orders.session_id.id <= last_session:
                orders.session_id._jb_validate_opening(orders, self)
            quote = getattr(self, "ferreteria_pos_sale_order_id", False)
            ref = "quote/%s" % quote.id if quote and self.move_type == "out_invoice" else "ticket/" + orders.pos_reference
            return "pos/" + orders.uuid, ref
        if self.id <= last_move or self.env.context.get("jb_from_pos"):
            raise UserError("Factura histórica o pedido POS sin identificar. Conciliar antes de emitir.")
        return "move/%s" % self.id, "move/%s" % self.id

    def _jb_run(self, annul=False):
        self.ensure_one()
        if self.env["ir.module.module"].sudo().search_count([
                ("name", "in", LEGACY), ("state", "in", ["installed", "to upgrade", "to remove"])]):
            raise UserError("Hay extensiones MegaPrint anteriores activas. Revisar la migración.")
        test = bool(self.company_id.pruebas_fel)
        self._jb_environment()
        kind = "Anulación" if annul else "Emisión"
        if annul:
            source = ref = "anular/" + self.firma_fel.upper()
        else:
            source, ref = self._jb_source()
        scope = [self.company_id.id, self.env.cr.dbname] if test else self.company_id.id
        key = identity(scope, test, kind, source)
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))", (key,))
        if not self.env.cr.fetchone()[0]:
            raise UserError("FEL en proceso. Espere y conserve el mismo pedido. %s" % key)
        log = Journal(self.env, self.company_id.id, test, kind, source, ref, self.journal_id.id)
        tree = self.dte_anulacion() if annul else self.dte_documento()
        xml = etree.tostring(tree, encoding="unicode")
        if not annul:
            xml = _sanitize_dte_xml(xml)
        resend = False
        try:
            previous = log.check_origin(key)
            # R13.9. Always on in the test environment; in production only with jb.fel.reenvio=1.
            params = self.env["ir.config_parameter"].sudo()
            resend = not annul and (test or params.get_param("jb.fel.reenvio") == "1")
            try:
                wait = max(30, int(params.get_param("jb.fel.reenvio_espera") or 60))
            except ValueError:
                wait = 60
            if not annul and source.startswith("pos/"):
                # R13.10. jb.fel.similar_pos: 1 (por defecto) el cajero confirma validando de nuevo;
                # 0 la autoriza Contabilidad en Coincidencias; no = no se revisa en el POS.
                mode = (params.get_param("jb.fel.similar_pos") or "1").strip().lower()
                log.similar_pos = {"1": "cajero", "no": "no"}.get(mode)
            # A corrected document (e.g. the NIT MegaPrint rejected) is screened like a new one.
            changed = bool(resend and previous and not previous[1] and previous[0] != fingerprint(xml))
            if not annul and previous and previous[0] == fingerprint(xml):
                # R6 did not store screening keys before receiving a certified XML.
                with self.env.registry.cursor() as cr:
                    cr.execute("""UPDATE jb_fel_log SET amount_key=%s,basket=%s
                        WHERE request_key=%s AND amount_key IS NULL AND digest=%s""",
                               sale_keys(xml)[:2] + (key, previous[0]))
            if not annul and (not previous or changed):
                keys = sale_keys(xml, with_consumer=True)
                amount = keys[0]
                if amount.startswith("NCRE/"):
                    origin = credit_origin(xml)
                    original = self._ferreteria_fel_original_move()
                    if not original or original.company_id != self.company_id or (original.firma_fel or "").strip().upper() != origin:
                        raise Hold("La referencia FEL no coincide con la factura original.")
                    if self.reversed_entry_id and self.reversed_entry_id != original:
                        raise Hold("La reversión y el origen FEL apuntan a facturas distintas.")
                    amount = "NCRE/" + origin
                guard = "jb-content/%s/%s/%s" % (self.company_id.id, test, amount)
                self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))", (guard,))
                if not self.env.cr.fetchone()[0]:
                    raise Hold("Hay una venta del mismo importe en proceso. Espere y revise el ticket.")
                log.check_similar(key, xml, keys)

            # Always create a fresh client and token. Cached results need no API.
            with transaction_http(self.env.cr.dbname, self.journal_id.id, test) as http:
                current = None
                def api():
                    nonlocal current
                    if current is None:
                        current = client(self.journal_id, test, http=http)
                    return current

                result = execute(log, api, key, xml, annul, query_only=bool(previous), previous=previous,
                                 resend=resend, wait=wait)
                if annul:
                    self._jb_annul_evidence(key, result, api)
            if not annul and previous and previous[1]:
                # An old cached authorization can be linked long after a crash.
                # Restart the screening window without sending anything.
                with self.env.registry.cursor() as cr:
                    cr.execute("UPDATE jb_fel_log SET finished=%s WHERE request_key=%s",
                               (datetime.utcnow(), key))
            return key, result
        except PendingCreditApproval:
            raise
        except (Hold, requests.RequestException, ValueError, etree.XMLSyntaxError) as exc:
            _logger.info("FEL detenida solicitud=%s uid=%s diario=%s causa=%s", key, self.env.uid,
                         self.journal_id.id, type(exc).__name__)
            log.diagnostic(key, diagnostic_label(exc))
            if not annul and self.move_type == "out_refund":
                msg = str(exc) if isinstance(exc, Hold) else diagnostic_label(exc)
                raise UserError("Nota de crédito · %s · Solicitud %s. Conserve este borrador. "
                                "Revise el intento original en Seguimiento MegaPrint antes de reintentar." % (msg, key)) from None
            if annul:
                raise UserError("Anulación no confirmada. Verifique el DTE con MegaPrint. No repita la anulación. " + key) from None
            msg = str(exc) if isinstance(exc, Hold) else "Respuesta no confirmada."
            if isinstance(exc, Confirm):
                raise UserError(msg) from None
            if resend and isinstance(exc, Rejected):
                raise UserError("MegaPrint rechazó la factura y no se emitió: %s. Corrija el dato y valide "
                                "de nuevo este mismo pedido. FEL %s" % (msg, key)) from None
            raise UserError("%s FEL %s. Conserve el pedido original. No cree otra venta ni vuelva a cobrar." %
                            (msg, key)) from None

    def action_post(self):
        if len(self) != 1 or self.move_type != "out_refund":
            return super().action_post()
        try:
            with self.env.cr.savepoint():
                return super().action_post()
        except PendingCreditApproval as exc:
            if not self.env.user.has_group(SPECIAL_GROUP):
                raise UserError(str(exc)) from None
            # The review was committed by the autonomous ledger cursor. The
            # client opens it in a fresh transaction (Odoo may use repeatable read).
            return {"type": "ir.actions.act_window", "name": "Advertencia FEL: posible duplicado",
                    "res_model": "jb.fel.review", "res_id": exc.review_id,
                    "views": [(self.env.ref("fel_megaprint_ferre.jb_pending_nc_form").id, "form")],
                    "target": "new", "context": {"create": False, "edit": False}}

    def _post(self, soft=True):
        recovery = self.env.context.get("jb_recovery")
        if (isinstance(recovery, tuple) and len(recovery) == 2 and recovery[0] is _RECOVERY
                and self.ids == [recovery[1]]):
            return super(Move, self.with_context(jb_recovery=None))._post(soft=False)
        for move in self.filtered(lambda m: m.state == "draft" and m.is_invoice()):
            if move.is_sale_document(include_receipts=True) and not move.requiere_certificacion("megaprint"):
                move._jb_protect()
        posting_start = monotonic()
        posted = super()._post(soft=soft)
        posting_ms = (monotonic() - posting_start) * 1000
        for move in posted:
            if move.state != "posted" or not move.requiere_certificacion("megaprint"):
                continue
            if move.fel_annulled:
                raise UserError("El DTE ya está anulado.")
            if move.firma_fel or move.serie_fel or move.numero_fel:
                raise UserError("El documento ya tiene datos FEL. Revisar antes de volver a publicar.")
            emission_start = monotonic()
            key, xml = move._jb_run()
            storage_start = monotonic()
            move._fel_store_certified_xml(move, xml, request_key=key, apply_na=True)
            move._jb_note("MegaPrint FEL %s · %s" % (key, move.firma_fel),
                          attachments=[("DTE.xml", xml.encode())])
            if move.company_id.pruebas_fel:
                _logger.info("FEL QA contabilizar_lote=%.0f emision=%.0f guardar_y_nota=%.0f ms",
                             posting_ms, 1000 * (storage_start - emission_start),
                             1000 * (monotonic() - storage_start))
        return posted

    def action_recover_megaprint_certified_xml(self):
        self.check_access("write")
        for move in self:
            if not move.firma_fel:
                raise UserError("Falta el UUID fiscal.")
            try:
                move._jb_environment()
                xml = client(move.journal_id, bool(move.company_id.pruebas_fel)).download(move.firma_fel)
            except (Hold, requests.RequestException, ValueError, etree.XMLSyntaxError):
                raise UserError("No se pudo verificar el XML de esta autorización.") from None
            if move.jb_request:
                with self.env.registry.cursor() as cr:
                    cr.execute("SELECT digest,auth FROM jb_fel_log WHERE request_key=%s", (move.jb_request,))
                    row = cr.fetchone()
                if not row or row[1] != move.firma_fel.upper():
                    raise UserError("El UUID no coincide con el registro FEL.")
                try:
                    validate(xml, row[0])
                except Hold as exc:
                    raise UserError(str(exc)) from None
            move._fel_store_certified_xml(move, xml, apply_na=True)
        return True

    def action_jb_open_annul(self):
        self.ensure_one()
        self.check_access("write")
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Se requiere un responsable de contabilidad.")
        if self.state != "posted" or self.fel_annulled or not self.firma_fel:
            raise UserError("Verifique el estado de la factura antes de anular.")
        wizard = self.env["jb.fel.annul.wizard"].create({
            "move_id": self.id, "authorization": self.firma_fel,
            "reason": (self.motivo_fel or "").strip() if self.move_type == "out_invoice" else False,
        })
        return {"type": "ir.actions.act_window", "name": "Anular FEL en MegaPrint",
                "res_model": wizard._name, "res_id": wizard.id, "view_mode": "form",
                "views": [(self.env.ref("fel_megaprint_ferre.jb_annul_form").id, "form")],
                "target": "new"}

    def action_annul_fel_megaprint(self):
        self.ensure_one()
        self.check_access("write")
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Se requiere un responsable de contabilidad.")
        for move in self:
            if move.state != "posted" or move.fel_annulled or not move.firma_fel or not move.requiere_certificacion("megaprint"):
                raise UserError("Se requiere un DTE certificado, publicado y vigente.")
            key, auth = move._jb_run(annul=True)
            move = move.with_context(jb_annul_guard=_ANNUL)
            try:
                move.button_draft()
                move.button_cancel()
            except UserError as exc:
                raise UserError("MegaPrint confirmó la anulación %s. Cancelación local pendiente. "
                                "Revise Seguimiento MegaPrint y concilie sin volver a enviar." % auth) from exc
            move.write({"fel_annulled": True, "jb_annul_request": key})
            move._jb_note("UUID de anulación: %s" % auth)
        return True


class Order(models.Model):
    _inherit = "pos.order"

    def _get_invoice_post_context(self):
        values = super()._get_invoice_post_context()
        return dict(values, jb_from_pos=True)



class Operation(models.Model):
    _name = "jb.fel.operation"
    _description = "Seguimiento de operaciones MegaPrint"
    _auto = False
    _log_access = False
    _order = "id desc"

    company_id = fields.Many2one("res.company", string="Empresa")
    journal_id = fields.Many2one("account.journal", string="Diario")
    created = fields.Datetime(string="Inicio")
    test = fields.Boolean(string="Pruebas")
    kind = fields.Char(string="Acción")
    reference = fields.Char(string="Referencia")
    source = fields.Char(string="Origen")
    request_key = fields.Char(string="Solicitud")
    auth = fields.Char(string="Autorización")
    status = fields.Char(string="Estado")
    first_diagnostic = fields.Char(string="Primer diagnóstico disponible")
    diagnostic = fields.Char(string="Último diagnóstico")
    actor = fields.Many2one("res.users", string="Operador")
    finished = fields.Datetime(string="Confirmación")
    move_id = fields.Many2one("account.move", string="Factura")

    def init(self):
        cr = self.env.cr
        cr.execute("""CREATE TABLE IF NOT EXISTS jb_fel_log (
            id bigserial PRIMARY KEY, created timestamp DEFAULT (now() AT TIME ZONE 'UTC'),
            company_id integer NOT NULL, journal_id integer NOT NULL, test boolean NOT NULL,
            kind text NOT NULL, source text NOT NULL, reference text NOT NULL,
            request_key text NOT NULL UNIQUE, digest text NOT NULL, result text, auth text, checked timestamp,
            UNIQUE(company_id,test,kind,reference), UNIQUE(test,kind,auth))""")
        cr.execute("""ALTER TABLE jb_fel_log ADD COLUMN IF NOT EXISTS amount_key text,
                    ADD COLUMN IF NOT EXISTS basket text, ADD COLUMN IF NOT EXISTS finished timestamp""")
        cr.execute("CREATE INDEX IF NOT EXISTS jb_fel_amount_idx ON jb_fel_log(company_id,test,amount_key)")
        cr.execute("CREATE INDEX IF NOT EXISTS jb_fel_basket_idx ON jb_fel_log(company_id,test,basket,id)")
        # The replay lookup spans environments. Its predicates intentionally
        # omit test, so the existing unique index cannot serve the full lookup.
        cr.execute("CREATE INDEX IF NOT EXISTS jb_fel_ref_idx ON jb_fel_log(company_id,kind,reference)")
        cr.execute("CREATE INDEX IF NOT EXISTS jb_fel_source_only_idx ON jb_fel_log(source)")
        # Refresh only pre-R8 signatures, in bounded batches on upgrade.
        last = 0
        while True:
            cr.execute("""SELECT id,result FROM jb_fel_log WHERE kind='Emisión'
                AND id>%s AND result IS NOT NULL AND (basket IS NULL OR left(basket,3)<>'v8:')
                ORDER BY id LIMIT 100""", (last,))
            rows = cr.fetchall()
            if not rows:
                break
            for last, xml in rows:
                amount, basket, _ = sale_keys(xml)
                cr.execute("UPDATE jb_fel_log SET amount_key=%s,basket=%s WHERE id=%s", (amount, basket, last))
        cr.execute("CREATE INDEX IF NOT EXISTS jb_fel_digest_idx ON jb_fel_log(journal_id,digest)")
        cr.execute("CREATE UNIQUE INDEX IF NOT EXISTS jb_fel_origin_unique ON jb_fel_log(company_id,kind,source)")
        cr.execute("SELECT to_regclass('jb_fel_cutover')")
        initial = cr.fetchone()[0] is None
        cr.execute("""CREATE TABLE IF NOT EXISTS jb_fel_cutover AS
            SELECT (SELECT coalesce(max(id),0) FROM account_move) AS last_move,
                   (SELECT coalesce(max(id),0) FROM pos_session) AS last_session""")
        from .cutover import install_snapshot
        install_snapshot(cr, initial)
        cr.execute("""ALTER TABLE jb_fel_log ADD COLUMN IF NOT EXISTS signed_annul text,
                    ADD COLUMN IF NOT EXISTS reply_annul text, ADD COLUMN IF NOT EXISTS diagnostic text,
                    ADD COLUMN IF NOT EXISTS nc_origin text, ADD COLUMN IF NOT EXISTS first_diagnostic text,
                    ADD COLUMN IF NOT EXISTS actor integer""")
        # R13.9: when and how the last registration ended, to decide if it may be sent again.
        cr.execute("""ALTER TABLE jb_fel_log ADD COLUMN IF NOT EXISTS sent_at timestamp,
                    ADD COLUMN IF NOT EXISTS outcome text""")
        # El reintento queda activo al instalar o actualizar. Solo se crea si no existe:
        # un valor puesto a mano (ej. 0 para apagarlo) se respeta en las siguientes actualizaciones.
        params = self.env["ir.config_parameter"].sudo()
        if not params.search_count([("key", "=", "jb.fel.reenvio")]):
            params.set_param("jb.fel.reenvio", "1")
        cr.execute("CREATE INDEX IF NOT EXISTS jb_fel_nc_idx ON jb_fel_log(company_id,test,nc_origin) WHERE nc_origin IS NOT NULL")
        cr.execute("""CREATE OR REPLACE VIEW jb_fel_operation AS
            SELECT l.id,l.created,l.company_id,l.journal_id,l.test,l.kind,l.reference,
                   l.source,l.request_key,l.auth,m.id AS move_id,
                   CASE WHEN l.auth IS NULL AND l.outcome='liberado' THEN 'Liberada'
                        WHEN l.auth IS NULL THEN 'Por verificar'
                        WHEN m.id IS NULL THEN 'Sin vincular' ELSE 'Vinculada' END AS status, l.diagnostic,l.actor,l.finished,l.first_diagnostic
            FROM jb_fel_log l LEFT JOIN account_move m ON
              (l.kind='Emisión' AND m.jb_request=l.request_key) OR
              (l.kind='Anulación' AND m.jb_annul_request=l.request_key)""")

    def action_verify(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Solo para responsables de contabilidad.")
        if self.kind != "Emisión" or self.auth:
            raise UserError("Solo se consultan emisiones pendientes.")
        key = self.request_key
        log = Journal(self.env, self.company_id.id, self.test, self.kind,
                      self.source, self.reference, self.journal_id.id)
        try:
            check_environment(self.env.cr.dbname, self.test,
                              self.env["ir.config_parameter"].sudo().get_param("jb.fel.live_db"))
            digest, _ = log.lookup(key)
            log.claim_query(key)
            result = client(self.journal_id, self.test).recover(key)
            log.finish(key, validate(result, digest), result)
        except (Hold, requests.RequestException, ValueError, etree.XMLSyntaxError) as exc:
            log.diagnostic(key, diagnostic_label(exc))
            raise UserError("Consulta sin confirmar. No se reenvió. %s" %
                            (str(exc) if isinstance(exc, Hold) else key)) from None
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_settle(self):
        """R13.9. Ask MegaPrint what happened with a pending emission and close it either way:
        adopt the certified document, or release the attempt when no document exists."""
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Solo para responsables de contabilidad.")
        if self.kind != "Emisión" or self.auth:
            raise UserError("Solo se resuelven emisiones pendientes.")
        params = self.env["ir.config_parameter"].sudo()
        if not (self.test or params.get_param("jb.fel.reenvio") == "1"):
            raise UserError("Active el parámetro jb.fel.reenvio para usar esta acción.")
        try:
            wait = max(30, int(params.get_param("jb.fel.reenvio_espera") or 60))
        except ValueError:
            wait = 60
        key = self.request_key
        log = Journal(self.env, self.company_id.id, self.test, self.kind,
                      self.source, self.reference, self.journal_id.id)
        try:
            check_environment(self.env.cr.dbname, self.test, params.get_param("jb.fel.live_db"))
            digest, _ = log.lookup(key)
            result = client(self.journal_id, self.test).status(key)
            if result:
                uid = validate(result, digest)
                log.finish(key, uid, result)
                message = ("MegaPrint sí certificó esta solicitud: %s. Quedó autorizada sin vincular. "
                           "Valide de nuevo el pedido original para vincularla, o anúlela si la venta no se hizo." % uid)
            else:
                # Never while a first registration may still be in progress.
                log.may_resend(key, wait)
                log.release(key, "Liberada por %s · MegaPrint sin documento" % self.env.user.login)
                _logger.info("FEL liberada solicitud=%s uid=%s", key, self.env.uid)
                message = ("MegaPrint no tiene ningún documento para esta solicitud. Se liberó: ya no bloquea "
                           "otras ventas y el pedido puede validarse de nuevo.")
        except (Hold, requests.RequestException, ValueError, etree.XMLSyntaxError) as exc:
            log.diagnostic(key, diagnostic_label(exc))
            raise UserError("Sin confirmar. No se cambió nada. %s" %
                            (str(exc) if isinstance(exc, Hold) else key)) from None
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"title": "Seguimiento MegaPrint", "message": message, "sticky": True,
                           "next": {"type": "ir.actions.client", "tag": "soft_reload"}}}


class Review(models.Model):
    _name = "jb.fel.review"
    _description = "Coincidencias MegaPrint"
    _order = "id desc"
    _rec_name = "reference"
    _log_access = False

    company_id = fields.Many2one("res.company", required=True)
    journal_id = fields.Many2one("account.journal", string="Diario nuevo", required=True)
    reference = fields.Char(string="Nueva referencia", required=True)
    original = fields.Char(string="Referencia anterior", required=True)
    amount_key = fields.Char(string="Tipo / moneda / total", required=True)
    previous_key = fields.Char(required=True)
    target_key = fields.Char(required=True)
    signature = fields.Char(required=True)
    test = fields.Boolean(string="Pruebas")
    created = fields.Datetime(string="Detección")
    requested_by = fields.Many2one("res.users", string="Usuario de origen")
    approved_by = fields.Many2one("res.users", string="Responsable")
    approved_at = fields.Datetime(string="Aprobación")
    consumed_at = fields.Datetime(string="Utilizada")
    pending_nc = fields.Boolean(string="Nota pendiente 016", readonly=True)
    nc_origin = fields.Char(string="UUID factura de origen", readonly=True)
    target_move_id = fields.Integer(string="ID de nueva nota", readonly=True)
    _sql_constraints = [
        ("unique_target", "unique(previous_key,target_key,signature,journal_id,reference)", "Revisión existente."),
    ]

    def init(self):
        self.env.cr.execute("CREATE INDEX IF NOT EXISTS jb_review_target_idx ON jb_fel_review(target_key,previous_key) WHERE consumed_at IS NULL")
        self.env.cr.execute("""CREATE UNIQUE INDEX IF NOT EXISTS jb_nc_review_once
            ON jb_fel_review(previous_key) WHERE pending_nc IS TRUE AND consumed_at IS NOT NULL""")

    def action_approve(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError("Solo para responsables de contabilidad.")
        now = datetime.utcnow()
        self.env.cr.execute('''UPDATE jb_fel_review SET approved_at=%s, approved_by=%s
            WHERE id=%s AND consumed_at IS NULL AND pending_nc IS NOT TRUE
            AND NOT EXISTS (SELECT 1 FROM jb_fel_log WHERE request_key=target_key)
            AND EXISTS (SELECT 1 FROM account_move WHERE jb_request=previous_key)''',
                            (now, self.env.uid, self.id))
        if not self.env.cr.rowcount:
            raise UserError("Revisión utilizada o sin factura original.")
        self.invalidate_recordset(["approved_by", "approved_at"])
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_approve_pending_nc(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group(SPECIAL_GROUP):
            raise UserError("Se requiere el permiso especial de excepciones FEL.")
        move = self.env["account.move"].browse(self.target_move_id).exists()
        if not move or not self.pending_nc or self.company_id not in self.env.companies:
            raise UserError("Revisión no válida para la empresa.")
        move.check_access("write")
        if (move.state != "draft" or move.move_type != "out_refund" or move.company_id != self.company_id
                or move.journal_id != self.journal_id or bool(move.company_id.pruebas_fel) != self.test):
            raise UserError("La nota cambió. Vuelva a confirmar desde la nota de crédito.")
        # Commit approval separately so the subsequent posting can see it. The prior
        # request and exact XML fingerprint are checked again before any registration.
        with self.env.registry.cursor() as cr:
            if not eligible_pending(cr, self.company_id.id, self.test, self.journal_id.id,
                                    self.previous_key, self.nc_origin, self.amount_key, lock=True):
                raise UserError("El intento anterior ya no reúne las condiciones. Consulte su estado.")
            cr.execute("""UPDATE jb_fel_review SET approved_at=%s,approved_by=%s
                WHERE id=%s AND pending_nc IS TRUE AND consumed_at IS NULL
                AND NOT EXISTS (SELECT 1 FROM jb_fel_log WHERE request_key=target_key)""",
                (datetime.utcnow(), self.env.uid, self.id))
            if cr.rowcount != 1:
                raise UserError("Revisión utilizada o solicitud nueva ya registrada.")
        action = move.action_post()
        if isinstance(action, dict):
            return action
        return {"type": "ir.actions.act_window", "name": "Nota de crédito",
                "res_model": "account.move", "res_id": move.id,
                "views": [(False,"form")], "target": "current"}
