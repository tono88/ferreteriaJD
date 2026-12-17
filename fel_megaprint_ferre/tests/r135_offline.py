import unittest,sys,types,base64
from pathlib import Path
from lxml import etree
from xml.sax.saxutils import escape
def offline(event,args):
    if event in ("socket.connect","socket.getaddrinfo","socket.sendto"):
        raise AssertionError("Sin red")
sys.addaudithook(offline)
pkg=types.ModuleType("qa_nc")
pkg.__path__=[str(Path(__file__).resolve().parents[1]/"models")]
sys.modules[pkg.__name__]=pkg
from qa_nc.credit_source import apply_original, Hold, required
from qa_nc.engine import fingerprint,execute
from unittest.mock import Mock
uid="E99B8B6B-9999-4000-8000-111111111111"
ns='xmlns="http://www.sat.gob.gt/dte/fel/0.2.0"'
def doc(kind,who,extra):
    return f"""<GTDocumento {ns}><SAT><DTE><DatosEmision>
    <DatosGenerales Tipo="{kind}" FechaHoraEmision="2026-12-02T00:00:00-06:00" CodigoMoneda="GTQ"/>
    <Emisor NITEmisor="111"/><Receptor {who}><DireccionReceptor><Direccion>Ciudad</Direccion></DireccionReceptor></Receptor>
    <Totales><GranTotal>10</GranTotal></Totales>{extra}</DatosEmision></DTE></SAT></GTDocumento>"""
src=doc("FACT",'IDReceptor="123" NombreReceptor="Original"','').replace("</DTE>",f'<Certificacion><NumeroAutorizacion Serie="SER" Numero="50">{uid}</NumeroAutorizacion></Certificacion></DTE>')
nc=doc("NCRE",'IDReceptor="CF" NombreReceptor="Actual" TipoEspecial="EXT"',f'<ReferenciasNota xmlns="http://www.sat.gob.gt/face2/ComplementoReferenciaNota/0.1.0" NumeroAutorizacionDocumentoOrigen="{uid}" MotivoAjuste="Descuento"/>').replace('12-02','12-16')
def build(*xml):
    return apply_original(etree.fromstring(nc),[base64.b64encode(x.encode()) for x in xml],uid,"SER","50")
class Origin(unittest.TestCase):
    def test_recipient(self):
        n=build(src)
        self.assertEqual(dict(required(n,"Receptor").attrib),{"IDReceptor":"123","NombreReceptor":"Original"})
        ref=required(n,"ReferenciasNota")
        self.assertEqual([ref.get(x) for x in ("FechaEmisionDocumentoOrigen","SerieDocumentoOrigen","NumeroDocumentoOrigen","MotivoAjuste")],["2026-12-02","SER","50","Descuento"])
        self.assertEqual(required(n,"DatosGenerales").get("FechaHoraEmision")[:10],"2026-12-16")
    def test_wrapper(self):
        self.assertEqual(required(build(nc,"<r><xml_dte>"+escape(src)+"</xml_dte></r>"),"Receptor").get("IDReceptor"),"123")
    def test_cf(self):
        self.assertEqual(required(build(src.replace('"123"','"CF"')),"Receptor").get("IDReceptor"),"CF")
    def test_cui(self):
        self.assertEqual(required(build(src.replace('IDReceptor=', 'TipoEspecial="CUI" IDReceptor=')),"Receptor").get("TipoEspecial"),"CUI")
    def test_missing(self):self.assertRaises(Hold,build,nc)
    def test_issuer(self):self.assertRaises(Hold,build,src.replace('111"','112"'))
    def test_conflict(self):self.assertRaises(Hold,build,src,src.replace("Original","Otro"))
    def test_uuid(self):self.assertRaises(Hold,build,src.replace(uid,uid[:-1]+"2"))
    def test_series(self):self.assertRaises(Hold,build,src.replace("SER","ABC"))
    def test_number(self):self.assertRaises(Hold,build,src.replace('Numero="50"','Numero="51"'))
    def test_currency(self):self.assertRaises(Hold,build,src.replace("GTQ","USD"))
    def test_dtd(self):self.assertRaises(Hold,build,"<!DOCTYPE GTDocumento>"+src)
    def test_prior(self):
        client=Mock()
        self.assertRaises(Hold,execute,Mock(),client,"prior",etree.tostring(build(src)),previous=(fingerprint(nc),None))
        client.assert_not_called()
if __name__=="__main__":unittest.main()
