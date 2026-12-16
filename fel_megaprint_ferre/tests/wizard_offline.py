"""Run wizard and XML builder with isolated doubles. No Odoo or outbound calls."""
import ast
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
from lxml import etree

root = Path(__file__).resolve().parents[1]
class UserError(Exception):
    pass

def method(file, name):
    module = ast.parse((root / "models" / file).read_bytes())
    fn, = [node for node in ast.walk(module) if isinstance(node, ast.FunctionDef) and node.name == name]
    env = dict(UserError=UserError, etree=etree, _=str, DTE_ANNUL_NS="http://www.sat.gob.gt/dte/fel/0.1.0",
               fields=NS(Datetime=datetime), pytz=NS(timezone=lambda zone:timezone.utc,utc=NS(localize=lambda x:x.replace(tzinfo=timezone.utc))))
    exec(compile(ast.Module(body=[fn], type_ignores=[]),file,"exec"),env)
    return env[name]

confirm = method("annul_wizard.py", "action_confirm")
build = method("notes.py", "dte_anulacion")

class Wizard(unittest.TestCase):
    def setUp(self):
        w = self.w = MagicMock()
        m = self.m = w.move_id
        w.env.user.has_group.return_value = True
        w.reason = "  Prueba de sistema & control  "
        w.authorization = m.firma_fel = "QA"
        m.state = "posted"
        m.fel_annulled = False
        m.company_id = 1
        w.env.companies = [1]
        m._ferreteria_fel_original_values.return_value = ("2026-01-01T10:00:00-06:00","123","CF")

    def test_reason_in_xml(self):
        self.m.write.side_effect=lambda vals:setattr(self.m,"motivo_fel",vals["motivo_fel"])
        confirm(self.w)
        self.m.action_annul_fel_megaprint.assert_called_once_with()
        xml = etree.fromstring(etree.tostring(build(self.m)))
        self.assertEqual(xml.xpath("string(//@MotivoAnulacion)"),self.w.reason.strip())
        self.assertEqual(xml.xpath("string(//@FechaEmisionDocumentoAnular)"),"2026-01-01T10:00:00-06:00")

    def block(self):
        with self.assertRaises(UserError):
            confirm(self.w)
        self.m.write.assert_not_called()
        self.m.action_annul_fel_megaprint.assert_not_called()

    def test_empty(self):
        for value in [False, " ", " - "]:
            self.w.reason=value
            self.block()

    def test_role(self):
        self.w.env.user.has_group.return_value=False
        self.block()

    def test_company(self):
        self.m.company_id=2
        self.block()

    def test_already_annulled(self):
        self.m.fel_annulled=True
        self.block()

    def test_other_authorization(self):
        self.m.firma_fel="other"
        self.block()

    def test_draft(self):
        self.m.state="draft"
        self.block()

    def test_view(self):
        view = etree.parse(str(root / "views" / "annul.xml"))
        self.assertEqual(len(view.xpath("//field[@name='reason' and @required='1']")),1)
        self.assertEqual(len(view.xpath("//button[@name='action_confirm' and @confirm]")),1)
        self.assertEqual(len(view.xpath("//button[@name='action_jb_open_annul']")),1)

if __name__ == "__main__":
    unittest.main()
