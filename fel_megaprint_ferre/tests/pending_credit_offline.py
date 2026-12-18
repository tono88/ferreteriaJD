import ast
from pathlib import Path
import sqlite3
import unittest
from decimal import Decimal

class UserError(Exception):
    pass

path = Path(__file__).resolve().parents[1] / "models/pending_credit.py"
tree = ast.parse(path.read_text(encoding="utf8"))
body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Assign))]
exec(compile(ast.Module(body=body,type_ignores=[]),str(path),"exec"))

class Cursor:
    def __init__(self,db):
        self.cr=db.cursor()
    def execute(self,sql,args):
        self.cr.execute(sql.replace(" FOR UPDATE OF l","").replace("%s","?"), tuple(float(a) if isinstance(a,Decimal) else a for a in args))
    def fetchone(self):
        return self.cr.fetchone()

class Eligibility(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE jb_fel_log(id,request_key,company_id,test,journal_id,kind,source,reference,
            auth,result,finished,diagnostic,nc_origin,amount_key);
        CREATE TABLE account_move(id,jb_request,company_id,journal_id,move_type,state,amount_total,
            firma_fel,reversed_entry_id,factura_original_id,fel_annulled);
        CREATE TABLE jb_fel_review(pending_nc,consumed_at,previous_key,target_key);
        INSERT INTO account_move VALUES(20,NULL,1,36,'out_refund','draft',10,NULL,10,NULL,0);
        INSERT INTO account_move VALUES(10,NULL,1,25,'out_invoice','posted',144,'ORIGIN',NULL,NULL,0);
        INSERT INTO jb_fel_log VALUES(1,'previous',1,0,36,'Emisi\u00f3n','move/20','move/20',
            NULL,NULL,NULL,'Consulta XML \u00b7 016 \u00b7 UUID',NULL,NULL);
        """)
        self.cur=Cursor(self.db)
    def valid(self, args=(1,False,36,"previous","ORIGIN","NCRE/GTQ/1E+1")):
        return eligible_pending(self.cur,*args)
    def test_valid(self):
        self.assertTrue(self.valid())
    def test_matching_stored_keys(self):
        self.db.execute("UPDATE jb_fel_log SET nc_origin='ORIGIN',amount_key='NCRE/GTQ/1E+1'")
        self.assertTrue(self.valid())
    def test_mismatch(self):
        for args in [(2,False,36,"previous","ORIGIN","NCRE/GTQ/1E+1"),
                     (1,True,36,"previous","ORIGIN","NCRE/GTQ/1E+1"),
                     (1,False,37,"previous","ORIGIN","NCRE/GTQ/1E+1"),
                     (1,False,36,"previous","OTHER","NCRE/GTQ/1E+1"),
                     (1,False,36,"previous","ORIGIN","NCRE/GTQ/5"),
                     (1,False,36,"previous","ORIGIN","FACT/GTQ/1E+1")]:
            self.assertFalse(self.valid(args))
    def test_protected_states(self):
        changes = [
            "UPDATE jb_fel_log SET auth='AUTH'",
            "UPDATE jb_fel_log SET result='XML'",
            "UPDATE jb_fel_log SET diagnostic='Registro \u00b7 005 \u00b7 firma'",
            "UPDATE jb_fel_log SET nc_origin='OTHER'",
            "UPDATE jb_fel_log SET amount_key='NCRE/GTQ/5'",
            "UPDATE account_move SET state='posted' WHERE id=20",
            "UPDATE account_move SET jb_request='previous' WHERE id=20",
            "UPDATE account_move SET fel_annulled=1 WHERE id=10",
            "UPDATE account_move SET factura_original_id=20 WHERE id=20",
            "INSERT INTO jb_fel_review VALUES(1,'used','previous','new')",
            "INSERT INTO jb_fel_review VALUES(1,'used','older','previous')"]
        for change in changes:
            with self.subTest(change=change):
                self.db.execute("SAVEPOINT testcase")
                self.db.execute(change)
                self.assertFalse(self.valid())
                self.db.execute("ROLLBACK TO testcase")
                self.db.execute("RELEASE testcase")
if __name__=="__main__":
    unittest.main()
