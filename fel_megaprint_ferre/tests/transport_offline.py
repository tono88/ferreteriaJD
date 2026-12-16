"""No sockets. Check token isolation across reused connections."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "models"))
import engine as e


class TransportTests(unittest.TestCase):
    def tearDown(self):
        for _, adapter in e._idle.values():
            adapter.close()
        e._idle.clear()

    def test_one_token_per_operation(self):
        tokens = []
        def post(url, **kwargs):
            self.assertFalse(kwargs['allow_redirects'])
            if url.endswith('/solicitarToken'):
                self.assertNotIn('Authorization', kwargs['headers'])
                tokens.append('synthetic-%s' % len(tokens))
                data = '<r><token>%s</token></r>' % tokens[-1]
            else:
                self.assertEqual(kwargs['headers']['Authorization'], 'Bearer ' + tokens[-1])
                data = '<r/>'
            return SimpleNamespace(status_code=200, content=data.encode())

        adapters = []
        with patch.object(e.requests.Session,'post',staticmethod(post)):
            for i in range(25):
                with e.transaction_http('qa', 1, True) as session:
                    self.assertFalse(session.cookies)
                    self.assertNotIn('Authorization', session.headers)
                    session.cookies.set('previous', 'synthetic')
                    adapter = session.adapters['https://']
                    self.assertEqual(adapter.max_retries.total,0)
                    adapters.append(adapter)
                    client = e.Client(True,'demo','demo',http=session)
                    client.call('solicitaFirma','FirmaDocumentoRequest')
                    client.call('registrarDocumentoUuid','RegistraDocumentoRequest')
        self.assertEqual(len(set(tokens)),25)
        self.assertEqual(len(set(adapters)),1)

    def test_scope_and_exclusive_checkout(self):
        with e.transaction_http('qa', 1, True) as a:
            first = a.adapters['https://']
            with e.transaction_http('qa', 1, True) as b:
                self.assertIsNot(first,b.adapters['https://'])
        for scope in [('other',1,True),('qa',2,True),('qa',1,False)]:
            with e.transaction_http(*scope) as s:
                self.assertIsNot(first,s.adapters['https://'])

    def test_error_drops_connection(self):
        with self.assertRaises(e.requests.Timeout):
            with e.transaction_http('qa',1,True):
                raise e.requests.Timeout()
        self.assertFalse(e._idle)

    def test_expiry_and_limit(self):
        with e.transaction_http('qa',1,True) as s:
            first = s.adapters['https://']
        with patch.object(e,'monotonic',return_value=e.monotonic()+60):
            with e.transaction_http('qa',1,True) as s:
                self.assertIsNot(first,s.adapters['https://'])
        for i in range(15):
            with e.transaction_http('qa',i,True):
                pass
        self.assertEqual(len(e._idle),8)


if __name__ == '__main__':
    unittest.main(verbosity=2)
