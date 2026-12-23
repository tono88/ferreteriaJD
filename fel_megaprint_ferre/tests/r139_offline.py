"""R13.9: reintento con el mismo identificador. Ejecutar con python -B tests/r139_offline.py.

Sin red ni Odoo. El certificador simulado responde con las mismas estructuras que
devolvió el ambiente de pruebas de MegaPrint el 2026-12-19:
  - registrarDocumentoUuid exitoso: tipo_respuesta 0 y uuid, sin xml_dte.
  - mismo id ya certificado: error 901, sin crear documento.
  - verificarDocumento: sin estado_documento si el id nunca llegó; con uuid si llegó
    (certificado o rechazado). retornarXML de un rechazado responde 016.
"""
import ast
import sqlite3
import sys
import unittest
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen"):
        raise AssertionError("Offline only")


if __name__ == "__main__":
    sys.addaudithook(offline)
models = Path(__file__).resolve().parents[1] / "models"
sys.path.insert(0, str(models))
import engine as e
from engine import Hold, Rejected, Confirm, sale_keys, fingerprint, credit_origin, parse, one  # noqa: F401 (Journal los usa)
import logging
IntegrityError = sqlite3.IntegrityError  # Journal lo referencia; sin dependencia de psycopg2
_logger = logging.getLogger("r139")

source = ast.parse((models / "operations.py").read_text("utf8"))
journal = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == "Journal")
exec(compile(ast.Module(body=[journal], type_ignores=[]), "operations.py", "exec"))


def dte(nit="CF", item="Martillo"):
    return ('<DTE><DatosEmision><DatosGenerales FechaHoraEmision="2026-12-19T00:00:00-06:00" Tipo="FACT" '
            'CodigoMoneda="GTQ"/><Emisor NITEmisor="120008122"/><Receptor IDReceptor="%s"/><Items><Item>'
            '<Descripcion>%s</Descripcion><Cantidad>1</Cantidad><Total>112</Total></Item></Items>'
            '<GranTotal>112</GranTotal></DatosEmision></DTE>') % (nit, item)


def errores(codigo, texto, extra=""):
    return ("<R><listado_errores><error><cod_error>%s</cod_error><desc_error>%s</desc_error></error>"
            "</listado_errores><tipo_respuesta>1</tipo_respuesta>%s</R>") % (codigo, texto, extra)


class MegaPrint(e.Client):
    """Certificador simulado con el comportamiento observado en QA."""

    def __init__(self):
        self.calls, self.docs, self.seen = [], {}, {}
        self.mode = "ok"            # ok | reject | connect | lost | late
        self.hidden = False         # el documento existe pero la consulta aún no lo ve

    def sent(self):
        return self.calls.count("registrarDocumentoUuid")

    def _certify(self, key, xml):
        uid = str(uuid.uuid4()).upper()
        self.docs[key] = (uid, xml.replace("</DTE>", '<NumeroAutorizacion Serie="QA" Numero="%d">%s'
                                           '</NumeroAutorizacion></DTE>' % (len(self.docs) + 1, uid)))
        return uid

    def call(self, endpoint, tag, key=None, **kw):
        self.calls.append(endpoint)
        root = e.parse(self._reply(endpoint, key, kw))
        e.check_reply(root, endpoint)
        return root

    def _reply(self, endpoint, key, kw):
        if endpoint == "solicitaFirma":
            return "<R><xml_dte><![CDATA[%s]]></xml_dte><tipo_respuesta>0</tipo_respuesta></R>" % kw["xml_dte"]
        if endpoint == "registrarDocumentoUuid":
            xml = kw["xml_dte"]
            if self.mode == "connect":
                raise e.requests.exceptions.ConnectTimeout("sin conexión")
            if key in self.docs:
                return errores("901", "El uuid emisor está asociado a un documento con uuid: x",
                               "<uuid>%s</uuid>" % str(uuid.uuid4()).upper())
            if self.mode == "reject" or 'IDReceptor="123"' in xml:
                self.seen[key] = str(uuid.uuid4()).upper()
                return errores("FEL_RCP800", "El NIT del Receptor es inválido.")
            if self.mode == "silent":
                raise e.requests.exceptions.ReadTimeout("sin respuesta y sin documento")
            uid = self._certify(key, xml)
            if self.mode in ("lost", "late"):
                self.hidden = self.mode == "late"
                raise e.requests.exceptions.ReadTimeout("respuesta perdida")
            return "<R><tipo_respuesta>0</tipo_respuesta><uuid>%s</uuid></R>" % uid
        if endpoint == "verificarDocumento":
            uid = None
            if key in self.docs and not self.hidden:
                uid = self.docs[key][0]
            elif key in self.seen:
                uid = self.seen[key]
            self.hidden = False
            if not uid:
                return "<R><tipo_respuesta>0</tipo_respuesta></R>"
            return ("<R><listado_documentos><estado_documento><tipo_respuesta>1</tipo_respuesta><uuid>%s</uuid>"
                    "</estado_documento></listado_documentos><tipo_respuesta>0</tipo_respuesta></R>") % uid
        if endpoint == "retornarXML":
            if self.mode == "xml_down":
                return errores("500", "Servicio no disponible")
            for uid, xml in self.docs.values():
                if uid == kw["uuid"]:
                    return "<R><xml_dte><![CDATA[%s]]></xml_dte><tipo_respuesta>0</tipo_respuesta><uuid>%s</uuid></R>" % (xml, uid)
            return errores("016", "No se ha encontrado un documento con el uuid enviado")
        raise AssertionError(endpoint)


class Cursor:
    def __init__(self, cur):
        self.cur = cur

    def execute(self, sql, args=()):
        self.cur.execute(sql.replace("%s", "?"),
                         tuple(x.isoformat(" ") if isinstance(x, datetime) else x for x in args))

    def fetchone(self):
        return self.cur.fetchone()

    def fetchall(self):
        return self.cur.fetchall()

    @property
    def rowcount(self):
        return self.cur.rowcount


class Cases(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE jb_fel_log(id INTEGER PRIMARY KEY, created DEFAULT CURRENT_TIMESTAMP, company_id, test, kind,
                source, reference, journal_id, request_key UNIQUE, digest, result, auth, checked, amount_key, basket,
                finished, diagnostic, first_diagnostic, actor, nc_origin, sent_at, outcome, reply_annul, signed_annul);
            CREATE TABLE account_move(jb_request, company_id, state, fel_annulled, firma_fel, jb_annul_request);
            CREATE TABLE jb_fel_review(id INTEGER PRIMARY KEY, previous_key, target_key, signature, journal_id, reference,
                company_id, original, amount_key, created, test, requested_by, approved_by, approved_at, consumed_at,
                pending_nc, nc_origin, target_move_id,
                UNIQUE(previous_key,target_key,signature,journal_id,reference));
        """)
        self.api = MegaPrint()
        self.key = e.identity(1, True, "Emisión", "pos/" + str(uuid.uuid4()))

    @contextmanager
    def cursor(self):
        with self.db:
            yield Cursor(self.db.cursor())

    def run_once(self, xml, resend=True, wait=60):
        """Lo mismo que hace _jb_run: revisar el origen, cribar si es nuevo o cambió, y ejecutar."""
        log = Journal(SimpleNamespace(registry=self, uid=42), 1, True, "Emisión", "pos/A", "ticket/A", 20)
        previous = log.check_origin(self.key)
        changed = bool(resend and previous and not previous[1] and previous[0] != fingerprint(xml))
        if not previous or changed:
            log.check_similar(self.key, xml, sale_keys(xml, with_consumer=True))
        return e.execute(log, self.api, self.key, xml, query_only=bool(previous), previous=previous,
                         resend=resend, wait=wait)

    def row(self, column):
        return self.db.execute("SELECT %s FROM jb_fel_log WHERE request_key=?" % column, (self.key,)).fetchone()[0]

    def age(self, seconds):
        old = (datetime.utcnow() - timedelta(seconds=seconds)).isoformat(" ")
        self.db.execute("UPDATE jb_fel_log SET created=?, sent_at=CASE WHEN sent_at IS NULL THEN NULL ELSE ? END", (old, old))
        self.db.commit()

    # ---- recuperación -------------------------------------------------
    def test_respuesta_perdida_se_recupera_sin_reenviar(self):
        self.api.mode = "lost"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.api.mode = "ok"
        result = self.run_once(dte())
        self.assertEqual(self.api.sent(), 1)
        self.assertEqual(len(self.api.docs), 1)
        self.assertEqual(self.row("auth"), self.api.docs[self.key][0])
        self.assertIn(self.row("auth"), result)

    def test_sin_conexion_reenvia_de_inmediato(self):
        self.api.mode = "connect"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.assertEqual(self.row("outcome"), "sin_conexion")
        self.api.mode = "ok"
        self.run_once(dte())
        self.assertEqual(len(self.api.docs), 1)
        self.assertIsNotNone(self.row("auth"))

    def test_rechazo_se_corrige_y_se_valida_el_mismo_pedido(self):
        self.assertRaises(Rejected, self.run_once, dte(nit="123"))
        self.assertEqual(self.row("outcome"), "rechazado")
        self.assertEqual(len(self.api.docs), 0)
        self.run_once(dte(nit="CF"))
        self.assertEqual(len(self.api.docs), 1)
        self.assertEqual(self.row("digest"), fingerprint(dte(nit="CF")))
        self.assertIsNotNone(self.row("auth"))

    def test_rechazo_repetido_no_bloquea(self):
        for _ in range(3):
            self.assertRaises(Rejected, self.run_once, dte(nit="123"))
        self.run_once(dte())
        self.assertEqual(len(self.api.docs), 1)

    # ---- protección contra envíos simultáneos --------------------------
    def test_respuesta_incierta_espera_antes_de_reenviar(self):
        self.api.mode = "silent"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.assertIsNone(self.row("outcome"))
        self.api.mode = "ok"
        with self.assertRaises(Hold) as ctx:
            self.run_once(dte())
        self.assertIn("Espere", str(ctx.exception))
        self.assertEqual(self.api.sent(), 1)          # no se reenvió
        self.age(61)
        self.run_once(dte())
        self.assertEqual(self.api.sent(), 2)
        self.assertEqual(len(self.api.docs), 1)

    def test_documento_tardio_se_adopta_por_901(self):
        self.api.mode = "late"                         # certificó, pero la consulta aún no lo ve
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.age(61)
        self.api.mode = "ok"
        self.api.hidden = True
        result = self.run_once(dte())                  # consulta: nada; reenvío: 901; se adopta el original
        self.assertEqual(len(self.api.docs), 1)
        self.assertIn(self.api.docs[self.key][0], result)
        self.assertEqual(self.row("auth"), self.api.docs[self.key][0])

    def test_certificado_y_luego_modificado_no_reenvia(self):
        self.api.mode = "lost"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.api.mode = "ok"
        with self.assertRaises(Hold) as ctx:
            self.run_once(dte(item="Otro producto"))
        self.assertIn("ya tiene una factura certificada", str(ctx.exception))
        self.assertEqual(self.api.sent(), 1)
        self.run_once(dte())                           # con el pedido original se recupera
        self.assertIsNotNone(self.row("auth"))

    def test_consulta_xml_caida_no_reenvia(self):
        self.api.mode = "lost"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.age(600)
        self.api.mode = "xml_down"
        self.assertRaises(Hold, self.run_once, dte())
        self.assertEqual(self.api.sent(), 1)

    def test_ya_certificado_no_llama_al_certificador(self):
        self.run_once(dte())
        calls = len(self.api.calls)
        self.run_once(dte())
        self.assertEqual(len(self.api.calls), calls)

    # ---- liberar un intento sin documento --------------------------------
    def other_sale(self):
        log = Journal(SimpleNamespace(registry=self, uid=42), 1, True, "Emisión", "pos/B", "ticket/B", 20)
        xml = dte()                                    # otro ticket, mismo tipo/moneda/total
        log.check_similar("OTRA-LLAVE", xml, sale_keys(xml, with_consumer=True))

    def test_pendiente_bloquea_y_liberada_no(self):
        self.api.mode = "silent"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.assertRaises(Hold, self.other_sale)        # hoy: bloquea toda venta del mismo total
        log = Journal(SimpleNamespace(registry=self, uid=42), 1, True, "Emisión", "pos/A", "ticket/A", 20)
        self.assertRaises(Hold, log.may_resend, self.key, 60)   # no se libera con un envío reciente
        self.age(61)
        self.assertIsNone(self.api.status(self.key))
        log.may_resend(self.key, 60)
        log.release(self.key, "Liberada por prueba")
        self.assertEqual(self.row("outcome"), "liberado")
        self.other_sale()                               # ya no bloquea
        self.api.mode = "ok"
        self.run_once(dte())                            # y si el pedido reaparece, se certifica una vez
        self.assertEqual(len(self.api.docs), 1)
        self.assertIsNotNone(self.row("auth"))

    def test_no_se_libera_lo_ya_certificado(self):
        self.run_once(dte())
        log = Journal(SimpleNamespace(registry=self, uid=42), 1, True, "Emisión", "pos/A", "ticket/A", 20)
        self.assertRaises(Hold, log.release, self.key, "x")

    # ---- bloqueos innecesarios ---------------------------------------------
    def try_sale(self, xml, source="pos/B", journal=20, key="OTRA-LLAVE"):
        log = Journal(SimpleNamespace(registry=self, uid=42), 1, True, "Emisión", source, source.replace("pos/", "ticket/"), journal)
        log.check_similar(key, xml, sale_keys(xml, with_consumer=True))

    def test_rechazo_no_bloquea_otras_ventas(self):
        self.assertRaises(Rejected, self.run_once, dte(nit="123"))
        self.try_sale(dte())                              # mismo total y productos, otro ticket: pasa
        self.try_sale(dte(nit="123"))

    def test_sin_conexion_no_bloquea_otras_ventas(self):
        self.api.mode = "connect"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.try_sale(dte())

    def test_incierto_solo_bloquea_la_misma_venta_en_la_misma_caja(self):
        self.api.mode = "silent"
        self.assertRaises(e.requests.RequestException, self.run_once, dte())
        self.assertRaises(Hold, self.try_sale, dte())                 # misma caja, mismos productos
        self.try_sale(dte(), journal=21)                              # otra sucursal
        self.try_sale(dte(item="Otro producto"))                      # mismo total, otros productos

    def link(self):
        self.db.execute("INSERT INTO account_move(jb_request, company_id, state) VALUES (?,1,'posted')", (self.key,))
        self.db.commit()

    def test_venta_similar_exige_mismo_cliente_y_misma_caja(self):
        self.run_once(dte(nit="4863461"))
        self.link()
        with self.assertRaises(Hold) as ctx:
            self.try_sale(dte(nit="4863461"))                         # mismo cliente, misma caja: se revisa
        self.assertIn("Venta similar", str(ctx.exception))
        self.try_sale(dte(nit="1234567"))                             # otro cliente
        self.try_sale(dte(nit="4863461"), journal=21)                 # otra sucursal

    def test_venta_similar_anterior_a_consumidor_final_no_bloquea(self):
        self.run_once(dte())                                          # venta a CF
        self.link()
        self.try_sale(dte(nit="4863461"))                             # luego un cliente con NIT compra lo mismo

    # ---- R13.10: venta similar confirmada por el cajero en el POS -------------
    def pos_sale(self, xml, mode="cajero", source="pos/B", key="LLAVE-B", uid=7):
        log = Journal(SimpleNamespace(registry=self, uid=uid), 1, True, "Emisión", source, source.replace("pos/", "ticket/"), 20)
        log.similar_pos = mode
        log.check_similar(key, xml, sale_keys(xml, with_consumer=True))
        return log

    def review(self, column):
        return self.db.execute("SELECT %s FROM jb_fel_review ORDER BY id DESC LIMIT 1" % column).fetchone()[0]

    def first_sale(self):
        self.run_once(dte(nit="4863461"))
        self.link()

    def test_cajero_confirma_validando_de_nuevo(self):
        self.first_sale()
        with self.assertRaises(Confirm) as ctx:
            self.pos_sale(dte(nit="4863461"))
        self.assertIn("presione Validar de nuevo", str(ctx.exception))
        self.assertIsNone(self.review("approved_at"))
        log = self.pos_sale(dte(nit="4863461"))                  # segunda validación del mismo pedido
        self.assertEqual(log.approval, self.review("id"))
        self.assertEqual(self.review("approved_by"), 7)           # queda el cajero como responsable
        log.reserve("LLAVE-B", "digest")                          # y la autorización se consume al emitir
        self.assertIsNotNone(self.review("consumed_at"))

    def test_otro_pedido_o_contenido_vuelve_a_avisar(self):
        self.first_sale()
        self.assertRaises(Confirm, self.pos_sale, dte(nit="4863461"))
        self.assertRaises(Confirm, self.pos_sale, dte(nit="4863461"), "cajero", "pos/C", "LLAVE-C")   # otro pedido
        self.pos_sale(dte(nit="4863461"))                         # el primero sí queda confirmado

    def test_aviso_vencido_pide_confirmar_otra_vez(self):
        self.first_sale()
        self.assertRaises(Confirm, self.pos_sale, dte(nit="4863461"))
        old = (datetime.utcnow() - timedelta(minutes=11)).isoformat(" ")
        self.db.execute("UPDATE jb_fel_review SET created=?", (old,)); self.db.commit()
        self.assertRaises(Confirm, self.pos_sale, dte(nit="4863461"))
        self.pos_sale(dte(nit="4863461"))

    def test_modo_contabilidad_no_cambia(self):
        self.first_sale()
        for _ in range(2):
            with self.assertRaises(Hold) as ctx:
                self.pos_sale(dte(nit="4863461"), None)
            self.assertNotIsInstance(ctx.exception, Confirm)
            self.assertIn("revisión contable", str(ctx.exception))

    def test_facturacion_sigue_pidiendo_contabilidad(self):
        self.first_sale()
        for _ in range(2):
            self.assertRaises(Hold, self.try_sale, dte(nit="4863461"), "move/77")

    def test_modo_no_revisar_en_pos(self):
        self.first_sale()
        self.pos_sale(dte(nit="4863461"), "no")
        self.assertEqual(self.db.execute("SELECT count(*) FROM jb_fel_review").fetchone()[0], 0)

    def test_pendiente_incierto_no_se_confirma_con_segundo_clic(self):
        self.api.mode = "silent"
        self.assertRaises(e.requests.RequestException, self.run_once, dte(nit="4863461"))
        for _ in range(2):
            with self.assertRaises(Hold) as ctx:
                self.pos_sale(dte(nit="4863461"))
            self.assertIn("emisión pendiente", str(ctx.exception))

    # ---- comportamiento anterior intacto si no se activa ---------------
    def test_sin_activar_conserva_el_bloqueo_anterior(self):
        self.assertRaises(Rejected, self.run_once, dte(nit="123"), False)
        with self.assertRaises(Hold) as ctx:
            self.run_once(dte(), False)
        self.assertIn("Cambió el documento", str(ctx.exception))
        self.assertEqual(self.api.sent(), 1)

    def test_901_sin_activar_sigue_siendo_error(self):
        other = MegaPrint()
        other.docs[self.key] = ("X", "x")
        log = SimpleNamespace(lookup=lambda k: None, reserve=lambda k, d: None)
        self.assertRaises(Hold, e.execute, log, other, self.key, dte())

    # ---- piezas ---------------------------------------------------------
    def test_estado_por_identificador(self):
        self.assertIsNone(self.api.status(self.key))            # nunca llegó
        self.api.seen[self.key] = str(uuid.uuid4()).upper()
        self.assertIsNone(self.api.status(self.key))            # rechazado: 016
        uid = self.api._certify(self.key, dte())
        self.assertIn(uid, self.api.status(self.key))            # certificado

    def test_nunca_enviado(self):
        from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError
        rq = e.requests
        self.assertTrue(e.never_sent(rq.exceptions.ConnectTimeout()))
        self.assertTrue(e.never_sent(rq.ConnectionError(MaxRetryError(None, "/", NewConnectionError(None, "x")))))
        self.assertFalse(e.never_sent(rq.exceptions.ReadTimeout()))
        self.assertFalse(e.never_sent(rq.ConnectionError(ProtocolError("Connection aborted"))))
        self.assertFalse(e.never_sent(Hold("HTTP 500.")))


if __name__ == "__main__":
    unittest.main()
