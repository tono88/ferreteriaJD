"""Run with python -B tests/offline.py. No database or network required."""
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "models"))
import engine as e

UID = "FE982595-A35A-4812-A132-F449F2C1AA85"
XML = '<DTE><DatosEmision><Receptor IDReceptor="CF"/><GranTotal>120</GranTotal></DatosEmision></DTE>'
CERT = XML.replace("</DTE>", '<NumeroAutorizacion Serie="ABCD" Numero="25">'+UID+'</NumeroAutorizacion></DTE>')
KEY = e.identity(3, True, "Emisión", "pos/abc")


class Log:
    def __init__(self):
        self.data = {}
        self.lock = threading.Lock()

    def lookup(self, k):
        with self.lock:
            return self.data.get(k)

    def reserve(self, k, digest):
        with self.lock:
            if k in self.data:
                raise e.Hold()
            self.data[k] = (digest, None)

    def claim_query(self, k):
        pass

    def finish(self, k, uid, result):
        with self.lock:
            self.data[k] = (self.data[k][0], result)


def response(xml):
    return e.parse("<r><xml_dte><![CDATA[%s]]></xml_dte></r>" % xml)


class Fake(e.Client):
    def __init__(self):
        self.calls = []
        self.timeout = self.down = False
        self.xml = CERT

    def call(self, endpoint, tag, key=None, **kw):
        self.calls.append(endpoint)
        if endpoint == "solicitaFirma":
            return response(kw["xml_dte"])
        if endpoint == "registrarDocumentoUuid" and self.timeout:
            raise e.requests.Timeout()
        if endpoint == "verificarDocumento" and self.down:
            raise e.requests.ConnectionError()
        if endpoint == "anularDocumentoXML":
            return e.parse("<r><uuid>%s</uuid></r>" % UID)
        return response(self.xml)


class Tests(unittest.TestCase):
    def setUp(self):
        self.db = Log()
        self.api = Fake()

    def send(self, xml=XML):
        return e.execute(self.db, self.api, KEY, xml)

    def tearDown(self):
        self.assertLessEqual(self.api.calls.count("registrarDocumentoUuid"), 1)

    def test_concurrency(self):
        barrier = threading.Barrier(16)
        original = self.api.call
        def race(endpoint, *a, **kw):
            if endpoint == "solicitaFirma":
                barrier.wait(10)
            return original(endpoint, *a, **kw)
        self.api.call = race
        def click(_):
            try:
                return self.send()
            except e.Hold:
                return None
        with ThreadPoolExecutor(16) as pool:
            results = list(pool.map(click, range(1000)))
        self.assertIn(CERT, results)
        self.assertEqual(self.api.calls.count("registrarDocumentoUuid"), 1)

    def test_lost_response_and_rollback(self):
        self.api.timeout = self.api.down = True
        with self.assertRaises(e.requests.Timeout):
            self.send()
        for _ in range(10):
            with self.assertRaises(e.requests.ConnectionError):
                self.send()
        self.api.down = False
        self.assertEqual(self.send(), CERT)
        self.assertEqual(self.api.calls.count("solicitaFirma"), 1)

    def test_local_failure_after_success(self):
        self.send()
        self.assertEqual(e.execute(self.db, None, KEY, XML), CERT)

    def test_crash_before_dispatch(self):
        self.db.reserve(KEY, e.fingerprint(XML))
        self.api.xml = ""
        with self.assertRaises(e.Hold):
            self.send()
        self.assertEqual(self.api.calls, ["verificarDocumento"])

    def test_wrong_customer(self):
        self.api.xml = CERT.replace("CF", "123")
        with self.assertRaises(e.Hold):
            self.send()
        self.assertIsNone(self.db.lookup(KEY)[1])

    def test_changed_total(self):
        self.send()
        with self.assertRaises(e.Hold):
            self.send(XML.replace("120", "125"))

    def test_invalid_auth(self):
        for xml in (XML, CERT.replace(UID, "bad"), CERT.replace('Numero="25"', 'Numero=""')):
            with self.assertRaises(e.Hold):
                e.validate(xml, e.fingerprint(XML))

    def test_separate_keys(self):
        for args in [(4,True,"Emisión","pos/abc"),(3,False,"Emisión","pos/abc"),
                     (3,True,"Anulación","pos/abc"),(3,True,"Emisión","pos/def")]:
            self.assertNotEqual(KEY,e.identity(*args))

    def test_annul_once(self):
        xml = '<r><DatosGenerales FechaHoraAnulacion="11" MotivoAnulacion="error"/></r>'
        for t in ("12", "13"):
            self.assertEqual(e.execute(self.db,self.api,"annul",xml.replace("11",t),True), UID)
        self.assertEqual(self.api.calls.count("anularDocumentoXML"),1)

    def test_ambiguous_annul(self):
        xml = '<r><DatosGenerales/></r>'
        self.db.reserve("a",e.fingerprint(xml,True))
        with self.assertRaises(e.Hold):
            e.execute(self.db,self.api,"a",xml,True)
        self.assertFalse(self.api.calls)

    def test_qa_nested_status_and_download_error(self):
        self.db.reserve(KEY,e.fingerprint(XML))
        verify=e.parse("<VerificaDocumentoResponse><listado_documentos><estado_documento>"
                       "<tipo_respuesta>1</tipo_respuesta><uuid>"+UID+"</uuid></estado_documento>"
                       "</listado_documentos><tipo_respuesta>0</tipo_respuesta></VerificaDocumentoResponse>")
        failure=e.parse("<RetornaXMLResponse><Listado_errores><error><cod_error>QA17</cod_error>"
                        "<desc_error>Ejemplo de prueba</desc_error></error></Listado_errores>"
                        "<tipo_respuesta>1</tipo_respuesta></RetornaXMLResponse>")
        self.api.call=Mock(side_effect=[verify,failure])
        with self.assertRaisesRegex(e.Hold,"QA17.*Ejemplo de prueba"):
            self.send()
        self.assertEqual([c.args[0] for c in self.api.call.call_args_list],["verificarDocumento","retornarXML"])
        self.assertIsNone(self.db.lookup(KEY)[1])

    def test_uuid_only(self):
        self.db.reserve(KEY,e.fingerprint(XML))
        self.api.call = Mock(side_effect=[e.parse("<r><uuid>%s</uuid></r>"%UID),response(CERT)])
        self.assertEqual(self.send(), CERT)
        self.assertEqual(self.api.call.call_args.args[0],"retornarXML")

    def test_contradictory_registration(self):
        other = "00000000-0000-4000-8000-000000000099"
        self.api.call = Mock(side_effect=[response(XML), e.parse(
            "<r><uuid>"+other+"</uuid><xml_dte><![CDATA["+CERT+"]]></xml_dte></r>")])
        with self.assertRaises(e.Hold):
            self.send()
        self.assertIsNone(self.db.lookup(KEY)[1])

    def test_contradictory_recovery(self):
        self.db.reserve(KEY, e.fingerprint(XML))
        self.api.call = Mock(return_value=e.parse(
            "<r><uuid>incorrecto</uuid><xml_dte><![CDATA["+CERT+"]]></xml_dte></r>"))
        with self.assertRaises(e.Hold):
            self.send()
        self.assertIsNone(self.db.lookup(KEY)[1])

    def test_many_retries_after_disconnect(self):
        self.api.timeout = True
        with self.assertRaises(e.requests.Timeout):
            self.send()
        for _ in range(1000):
            self.assertEqual(self.send(), CERT)
        self.assertEqual(self.api.calls.count("verificarDocumento"), 1)
        self.assertEqual(self.api.calls.count("registrarDocumentoUuid"), 1)

    def test_production_guards(self):
        for db in ("qa_jb_test", "FerreBack", "ferreback_2"):
            with self.assertRaises(e.Hold):
                e.check_environment(db, False, db)
            e.check_environment(db, True, None)
        with self.assertRaises(e.Hold):
            e.check_environment("clone", False, "original")
        e.check_environment("original", False, "original")

    def test_redirect(self):
        with patch.object(e.requests,"post",return_value=Mock(status_code=307)) as p:
            with self.assertRaises(e.Hold):
                e.Client(True,"fake","fake")
            self.assertFalse(p.call_args.kwargs["allow_redirects"])

    def test_bad_xml(self):
        with self.assertRaises(e.Hold):
            e.parse("<!DOCTYPE r><r/>")
        with self.assertRaises(e.etree.XMLSyntaxError):
            e.parse("<r>")

    def test_registration_rejected(self):
        self.api.call = Mock(side_effect=[response(XML),e.parse("<r><tipo_respuesta>1</tipo_respuesta></r>")])
        with self.assertRaises(e.Hold):
            self.send()
        self.assertIsNone(self.db.lookup(KEY)[1])
        self.api.call = Mock(return_value=response(CERT))
        self.assertEqual(self.send(),CERT)
        self.assertEqual(self.api.call.call_args.args[0],"verificarDocumento")

    def test_throttle_before_token(self):
        self.db.reserve(KEY,e.fingerprint(XML))
        self.db.claim_query = Mock(side_effect=e.Hold("wait"))
        factory = Mock()
        with self.assertRaises(e.Hold):
            e.execute(self.db,factory,KEY,XML)
        factory.assert_not_called()

    def test_read_only(self):
        with self.assertRaises(e.Hold):
            e.execute(self.db,self.api,KEY,XML,query_only=True)
        self.assertFalse(self.api.calls)


if __name__ == "__main__":
    unittest.main(verbosity=2)
