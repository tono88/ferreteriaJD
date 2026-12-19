"""R8 screening regressions. Only SQLite in memory, no Odoo registry or network."""
import ast
import sys
import sqlite3
import unittest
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
from engine import credit_origin, Hold, sale_keys, fingerprint

# Run the actual Journal class without loading any ORM dependencies.
source = ast.parse((models / "operations.py").read_text("utf8"))
journal = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == "Journal")
exec(compile(ast.Module(body=[journal], type_ignores=[]), "operations.py", "exec"))


def doc(lines, receiver="123456"):
    items = "".join(f"<Item><Descripcion>{product}</Descripcion><Cantidad>{qty}</Cantidad>"
                    f"<Total>{qty*112}</Total></Item>" for product, qty in lines)
    return (f'<DatosEmision><DatosGenerales Tipo="FACT" CodigoMoneda="GTQ"/>'
            f'<Receptor IDReceptor="{receiver}"/><Items>{items}</Items>'
            '<Totales><GranTotal>1568.00</GranTotal></Totales></DatosEmision>')


class TestR8(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE jb_fel_log(id INTEGER PRIMARY KEY,company_id,test,kind,reference,request_key,
                amount_key,basket,created,finished,source,journal_id,digest,result,auth,reply_annul,nc_origin,diagnostic,first_diagnostic);
            CREATE TABLE account_move(jb_request,company_id,state,fel_annulled,firma_fel,jb_annul_request);
            CREATE TABLE jb_fel_review(id INTEGER PRIMARY KEY,previous_key,target_key,signature,
                journal_id,reference,company_id,original,amount_key,created,test,requested_by,
                approved_at,consumed_at,pending_nc,UNIQUE(previous_key,target_key,signature,journal_id,reference));
            INSERT INTO account_move VALUES ('first',1,'posted',0,'UUID1',NULL);
        """)
        self.original = doc([("Tornillo",14)])
        amount, basket, _ = sale_keys(self.original)
        self.db.execute("INSERT INTO jb_fel_log VALUES(1,1,1,'Emisión','ticket/A','first',?,?,?,NULL,'pos/A',20,'digest','cert','UUID1',NULL,NULL,NULL,NULL)",
                        (amount, basket, (datetime.utcnow()-timedelta(minutes=16)).isoformat(" ")))
        self.db.execute("ALTER TABLE jb_fel_log ADD COLUMN outcome")  # R13.9
        self.db.commit()
        self.log = Journal(SimpleNamespace(registry=self,uid=42),1,True,"Emisión","pos/B","ticket/B",20)

    @contextmanager
    def cursor(self):
        cur = self.db.cursor()
        def query(sql, args):
            cur.execute(sql.replace("%s","?"),tuple(x.isoformat(" ") if isinstance(x,datetime) else x for x in args))
        with self.db:
            yield SimpleNamespace(execute=query,fetchone=cur.fetchone,fetchall=cur.fetchall)

    def annul(self):
        self.db.execute("UPDATE account_move SET state='cancel',fel_annulled=1,jb_annul_request='void'")
        self.db.execute("""INSERT INTO jb_fel_log
            (company_id,test,kind,reference,request_key,source,finished,auth,result,reply_annul)
            VALUES (1,1,'Anulación','anular/UUID1','void','anular/UUID1','2026','UUID2','UUID2','<ok/>')""")
        self.db.commit()

    def test_confirmed_void(self):
        self.assertRaises(Hold,self.log.check_similar,"second",self.original)
        self.annul()
        self.log.check_similar("second",self.original)
        self.assertIsNone(self.log.approval)

    def test_void_requires_evidence(self):
        self.annul()
        for change in ["auth=NULL","result='other'","source='anular/wrong'","company_id=2",
                       "test=0","finished=NULL","reply_annul=NULL"]:
            with self.subTest(change=change):
                self.db.execute("UPDATE jb_fel_log SET "+change+" WHERE request_key='void'")
                self.assertRaises(Hold,self.log.check_similar,"second",self.original)
                self.db.execute("DELETE FROM jb_fel_log WHERE request_key='void'")
                self.annul()

    def test_local_cancel_insufficient(self):
        self.db.execute("UPDATE account_move SET state='cancel',fel_annulled=1")
        self.assertRaises(Hold,self.log.check_similar,"second",self.original)

    def test_original_still_reserved(self):
        self.annul()
        same = Journal(SimpleNamespace(registry=self,uid=42),1,True,"Emisión","pos/A","ticket/A",20)
        self.assertEqual(same.check_origin("first"),("digest","cert"))
        self.assertRaises(Hold,same.check_origin,"changed")

    def test_consumer(self):
        for receiver in ("CF"," cf ","C/F","","  "):
            self.log.check_similar("second",doc([("Tornillo",14)],receiver))
        self.assertEqual(self.db.execute("SELECT count(*) FROM jb_fel_review").fetchone()[0],0)

    def test_consumer_pending(self):
        self.db.execute("DELETE FROM account_move")
        self.assertRaises(Hold,self.log.check_similar,"second",doc([("Tornillo",14)],"CF"))

    def test_identified_or_special(self):
        for attr in ('TipoEspecial="CUI" IDReceptor="CF"', 'IDReceptor="123"', ''):
            xml=self.original.replace('IDReceptor="123456"',attr)
            self.assertRaises(Hold,self.log.check_similar,"second",xml)

    def test_sixteen_minutes(self):
        self.assertRaises(Hold,self.log.check_similar,"second",self.original)
        self.assertEqual(self.db.execute("SELECT requested_by FROM jb_fel_review").fetchone(),(42,))

    def test_split(self):
        split = doc([("TORNILLO ",7),("Tornillo",7)])
        self.assertNotEqual(fingerprint(split),fingerprint(self.original))
        self.assertRaises(Hold,self.log.check_similar,"second",split)

    def test_order(self):
        self.assertEqual(sale_keys(doc([("A",3),("B",11)])),sale_keys(doc([("B",11),("A",2),("A",1)])))

    def test_distinct_product(self):
        self.log.check_similar("second",doc([("Tuerca",14)]))

    def test_receiver_change_requires_review(self):
        other = doc([("Tornillo",14)],"ANOTHER")
        self.assertNotEqual(sale_keys(other)[2],sale_keys(self.original)[2])
        self.assertRaises(Hold,self.log.check_similar,"second",other)

    def test_window_and_persistent_review(self):
        self.assertRaises(Hold,self.log.check_similar,"second",self.original)
        self.db.execute("UPDATE jb_fel_log SET created='2001-01-01'")
        self.db.commit()
        self.assertRaises(Hold,self.log.check_similar,"second",self.original)
        self.log.check_similar("third",self.original)

    def test_unlinked_never_expires(self):
        self.db.execute("DELETE FROM account_move")
        self.db.execute("UPDATE jb_fel_log SET created='2001-01-01'")
        self.db.commit()
        self.assertRaises(Hold,self.log.check_similar,"second",self.original)


if __name__=="__main__":
    unittest.main(verbosity=2)
