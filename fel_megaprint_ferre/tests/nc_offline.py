"""NCRE regression tests, simulated SQL and no HTTP."""
import sys
import unittest
import screening_offline as s
sys.addaudithook(s.offline)
import engine as e
from unittest.mock import Mock
A="3921F155-1000-4000-8000-100000000001"
B="3921F155-1000-4000-8000-100000000002"

def nc(origin,receiver="CF"):
    return s.doc([("Descuento",14)],receiver).replace('Tipo="FACT"', 'Tipo="NCRE"').replace(
        '</DatosEmision>',f'<ReferenciasNota NumeroAutorizacionDocumentoOrigen="{origin}"/></DatosEmision>')

class Notes(unittest.TestCase):
    setUp=s.TestR8.setUp
    cursor=s.TestR8.cursor
    def prior(self,linked=False,origin=A):
        amount,basket,_=e.sale_keys(nc(A))
        self.db.execute("update jb_fel_log set amount_key=?,basket=?,nc_origin=?,auth=NULL,result=NULL",(amount,basket,origin))
        if not linked:
            self.db.execute("delete from account_move")
        else:
            self.db.execute("update jb_fel_log set auth='UUID1',result='ok'")
        self.db.commit()
    def test_distinct_pending(self):
        self.prior()
        for buyer in ("CF","123"):
            self.log.check_similar("second",nc(B,buyer))
    def test_distinct_finished(self):
        self.prior(True)
        self.log.check_similar("second",nc(B))
    def test_same_pending(self):
        self.prior()
        for xml in [nc(A),nc(A.lower(),"123"),nc(A).replace("1568.00","1.00")]:
            self.assertRaises(e.Hold,self.log.check_similar,"second",xml)
    def test_same_finished(self):
        self.prior(True)
        self.assertRaisesRegex(e.Hold,"similar",self.log.check_similar,"second",nc(A))
    def test_legacy_pending(self):
        self.prior(False,None)
        self.assertRaises(e.Hold,self.log.check_similar,"second",nc(B))
    def test_missing_origin(self):
        self.assertRaises(e.Hold,self.log.check_similar,"second",nc(""))
    def test_first_preserved(self):
        self.prior()
        self.log.diagnostic("first","Registro")
        self.log.diagnostic("first","Consulta")
        self.assertEqual(self.db.execute("select first_diagnostic, diagnostic from jb_fel_log").fetchone(),("Registro","Consulta"))
    def test_no_leak(self):
        with self.assertRaises(e.Hold) as err:
            e.check_reply(e.parse("<r><cod_error>123</cod_error><desc_error>Receptor Ana 123456789</desc_error></r>"),"registrarDocumentoUuid")
        self.assertEqual(e.diagnostic_label(err.exception),"Registro · 123 · receptor")
    def test_changed_payload_no_call(self):
        client=Mock()
        with self.assertRaisesRegex(e.Hold,"Cambió"):
            e.execute(self.log,client,"first",nc(A).replace("1568.00","10.00"),previous=(e.fingerprint(nc(A)),None))
        client.assert_not_called()
    def test_reservation(self):
        self.db.execute("alter table jb_fel_log add column actor integer")
        self.log.check_similar("second",nc(B))
        self.log.reserve("second",e.fingerprint(nc(B)))
        self.assertEqual(self.db.execute("select nc_origin from jb_fel_log where request_key='second'").fetchone(),(B,))

if __name__=="__main__":
    unittest.main(verbosity=2)
