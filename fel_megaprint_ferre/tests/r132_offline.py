"""R13.2. Reproduce the missing XML with a fake certifier and no network."""
import sys
def deny(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise AssertionError("offline")
sys.addaudithook(deny)
import unittest
from unittest.mock import Mock, patch
from offline import e, Log, Fake, XML, CERT, UID, response

empty = e.parse("<r><tipo_respuesta>0</tipo_respuesta></r>")

class MissingXML(unittest.TestCase):
    def setUp(self):
        self.log = Log()
        self.api = Fake()
        self.factory = Mock(return_value=self.api)
        self.pause = patch.object(e, "sleep").start()
        self.addCleanup(patch.stopall)

    def send(self, source="pos/qa-ticket"):
        key = e.identity(1, True, "Emisión", source)
        return e.execute(self.log, self.factory, key, XML)

    def simulate(self, results):
        self.api.call = Mock(side_effect=[response(XML), empty, *results])

    def tearDown(self):
        calls = [x.args[0] for x in self.api.call.call_args_list]
        self.assertEqual(calls.count("registrarDocumentoUuid"), 1)
        self.assertEqual(calls.count("solicitaFirma"), 1)
        self.assertNotIn("anularDocumentoXML", calls)

    def test_pos_delayed(self):
        self.simulate([empty, empty, response(CERT)])
        self.assertEqual(self.send(), CERT)
        self.assertEqual(self.send(), CERT)
        self.assertEqual(self.factory.call_count, 1)
        self.assertEqual(self.pause.call_count, 2)

    def test_invoice_delayed(self):
        self.simulate([empty, response(CERT)])
        self.assertEqual(self.send("move/99"), CERT)
        self.assertEqual(self.pause.call_count, 1)

    def test_pending_then_same_ticket(self):
        self.simulate([empty]*3 + [response(CERT)])
        with self.assertRaises(e.PendingXML):
            self.send()
        self.assertEqual(self.send(), CERT)
        self.assertFalse(hasattr(self.api, "_poll_timeout"))

    def test_explicit_error(self):
        self.simulate([e.parse("<r><tipo_respuesta>1</tipo_respuesta></r>")])
        with self.assertRaises(e.Hold):
            self.send()
        self.pause.assert_not_called()

    def test_mismatch(self):
        self.simulate([empty, response(CERT.replace("120", "121"))])
        with self.assertRaises(e.Hold):
            self.send()
        self.assertIsNone(next(iter(self.log.data.values()))[1])

    def test_immediate(self):
        self.api.call = Mock(side_effect=[response(XML), response(CERT)])
        self.assertEqual(self.send(), CERT)
        self.pause.assert_not_called()

    def test_timeout(self):
        self.simulate([empty, e.requests.Timeout()])
        with self.assertRaises(e.requests.Timeout):
            self.send()
        self.assertFalse(hasattr(self.api, "_poll_timeout"))

if __name__ == "__main__":
    unittest.main()
