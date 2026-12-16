"""Run separately with python -I -B tests/r13_offline.py. No registry, network, child processes or real data."""
import sys
def deny(event,args):
    if event in ('socket.connect','socket.getaddrinfo','socket.sendto','socket.bind','subprocess.Popen','os.system'):
        raise AssertionError("offline tests")
sys.addaudithook(deny)
import ast, base64, requests, unittest
from types import SimpleNamespace as NS
from pathlib import Path
from contextlib import nullcontext
from datetime import datetime
from unittest.mock import MagicMock, Mock
from lxml import etree
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'models'))
from engine import *
from clean import _sanitize_dte_xml
from sqlite3 import IntegrityError
class UserError(Exception): pass
_RECOVERY=object()
LEGACY=()
def extract(file,name,methods):
    src=ast.parse((root/'models'/file).read_bytes())
    for node in src.body:
        if isinstance(node,ast.ClassDef) and node.name==name:
            node.body=[n for n in node.body if isinstance(n,ast.FunctionDef) and n.name in methods]
            node.bases=[]
            exec(compile(ast.Module(body=[node],type_ignores=[]),file,'exec'),globals())
        if isinstance(node,ast.FunctionDef) and node.name=='check_dte':
            exec(compile(ast.Module(body=[node],type_ignores=[]),file,'exec'),globals())
extract('recovery.py','Recovery',['action_post_without_fel','_jb_restore_verified'])
extract('pdf.py','AccountMove',['_jb_fetch_pdf','_jb_annul_evidence'])
extract('operations.py','Move',['_post'])
uid='1C1F1E9E-837E-4D44-85D4-EA1289891772'
xml="""<DTE><DatosEmision><DatosGenerales FechaHoraEmision="2026-01-05T14:09:00-06:00" Tipo="FACT" CodigoMoneda="GTQ"/><Emisor NITEmisor="123"/><Receptor IDReceptor="CF"/><Items><Item><Descripcion>X</Descripcion><Cantidad>1</Cantidad><Total>112</Total></Item></Items><GranTotal>112</GranTotal></DatosEmision><NumeroAutorizacion Serie="ABC" Numero="15">%s</NumeroAutorizacion></DTE>"""%uid
class Cases(unittest.TestCase):
    def setUp(self):
        global client
        client=Mock()
        client.return_value.download.return_value=xml
        m=self.m=Recovery()
        m.requiere_certificacion=Mock(return_value=True);m.id=51;m.ids=[51];m.state='draft';m.invoice_date=datetime(2026,1,5).date()
        m.company_id=NS(id=1,pruebas_fel=True);m.journal_id=NS(id=1)
        m.firma_fel=uid;m.serie_fel='ABC';m.numero_fel='15';m.move_type='out_invoice'
        m.jb_request=m.fel_annulled=m.jb_annul_request=False
        m.dte_documento=lambda:parse(xml.replace('14:09:00','00:00:00'))
        m.ensure_one=Mock();m.check_access=Mock();m._jb_environment=Mock()
        m.env=MagicMock();m.env.companies=[m.company_id];m.env.uid=12
        m.env.user.has_group.return_value=True
        m.env['ir.module.module'].sudo().search_count.return_value=0
        m.env.cr.dbname='qa_jb_fake';m.env.cr.savepoint.return_value=nullcontext()
        m.env.cr.fetchone.side_effect=[(True,)]*3+[(51,),None]
        m.env.cr.execute.side_effect=lambda sql,args:self.assertEqual(sql.count('%s'),len(args))
        m.env.registry.cursor.return_value.__enter__.return_value.fetchall.return_value=[]
        m.sudo=Mock(return_value=NS(pos_order_ids=[]));m.flush_recordset=Mock()
        m.with_context=Mock(return_value=m);m._fel_store_certified_xml=Mock();m.message_post=Mock()
        def post(soft):
            self.assertFalse(soft)
            self.assertIs(m.with_context.call_args.kwargs['jb_recovery'][0],_RECOVERY)
            m.state='posted'
            return m
        m._post=Mock(side_effect=post)
    def test_verified(self):
        self.assertTrue(self.m.action_post_without_fel())
        client.return_value.download.assert_called_once_with(uid)
        client.return_value.call.assert_not_called()
        self.m.message_post.assert_called_once()
        with self.assertRaises(UserError):self.m.action_post_without_fel()
    def test_unprivileged(self):
        self.m.env.user.has_group.return_value=False
        with self.assertRaises(UserError):self.m.action_post_without_fel()
        client.assert_not_called()
    def test_annulled(self):
        self.m.fel_annulled=True
        with self.assertRaises(UserError):self.m.action_post_without_fel()
    def test_no_uuid(self):
        self.m.firma_fel=False
        with self.assertRaises(UserError):self.m.action_post_without_fel()
    def test_another_move(self):
        self.m.env.cr.fetchone.side_effect=[(True,)]*5
        with self.assertRaises(UserError):self.m.action_post_without_fel()
        client.assert_not_called()
    def test_pending(self):
        self.m.env.registry.cursor.return_value.__enter__.return_value.fetchall.return_value=[('k',True,1,1,'Emisión',None,'','move/51')]
        with self.assertRaises(UserError):self.m.action_post_without_fel()
        client.assert_not_called()
    def test_mismatch(self):
        for a,b in [('112','113'),('ABC','XYZ'),('CF','XX'),('01-05','01-06'),('123','124'),('FACT','NCRE'),(uid,uid[::-1])]:
            with self.assertRaises((Hold,ValueError)):check_dte(self.m,xml.replace(a,b))
    def test_failed_read(self):
        client.return_value.download.side_effect=requests.Timeout
        with self.assertRaises(UserError):self.m.action_post_without_fel()
        self.m._post.assert_not_called()
    def test_pdf(self):
        a=AccountMove();a.write=Mock();a._jb_note=Mock()
        service=Mock()
        payload=base64.b64encode(b'%PDF-1.4 test\n%%EOF').decode()
        service.call.side_effect=[parse('<r/>'),parse('<r><pdf>'+payload+'</pdf></r>')]
        self.assertTrue(a._jb_fetch_pdf(service,uid,'signed',True))
        self.assertEqual(service.call.call_count,2)
        self.assertEqual(service.call.call_args.kwargs['xml_dte'],'signed')
        self.assertLessEqual(len(a.write.call_args.args[0]['name_pdf_fel']),32)
        self.assertTrue(all(c.args[0]=='retornarPDF' for c in service.call.call_args_list))
    def test_pdf_timeout(self):
        a=AccountMove();a._jb_note=Mock();a._jb_annul_record=lambda k:(uid,'signed','reply')
        a.env=MagicMock();a.env.cr.savepoint.return_value=nullcontext()
        service=Mock();service.return_value.call.side_effect=requests.Timeout
        a._jb_annul_evidence('key',uid,service)
        self.assertEqual(a._jb_note.call_count,2)
        self.assertEqual(service.return_value.call.call_count,1)
    def test_schema(self):
        for f in root.rglob('*.xml'):etree.parse(str(f))
        for f in root.rglob('*.py'):compile(f.read_bytes(),str(f),'exec')
        self.assertIn('action_post_without_fel',(root/'views/annul.xml').read_text('utf8'))
if __name__=='__main__':unittest.main(verbosity=2)


