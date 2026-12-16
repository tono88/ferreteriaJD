from lxml import etree
NSMAP = {"dte":"http://www.sat.gob.gt/dte/fel/0.2.0", "ds":"http://www.w3.org/2000/09/xmldsig#"}

def _as_text(x):
    if x is None:
        return ""
    if isinstance(x, bytes):
        try:
            return x.decode("utf-8", errors="ignore")
        except Exception:
            return repr(x)
    return str(x)

def _sanitize_dte_xml(dte_xml: str) -> str:
    if not dte_xml:
        return dte_xml
    try:
        parser = etree.XMLParser(remove_blank_text=True)
        root = etree.fromstring(_as_text(dte_xml).encode("utf-8", errors="ignore"), parser=parser)

        # Quitar Frase 4
        for frase in root.xpath(".//dte:Frase[@TipoFrase='4']", namespaces=NSMAP):
            par = frase.getparent()
            if par is not None:
                par.remove(frase)

        # Impuestos en cero (por Item)
        for imp in root.xpath(".//dte:Item/dte:Impuestos/dte:Impuesto", namespaces=NSMAP):
            m = imp.find("dte:MontoImpuesto", namespaces=NSMAP)
            if m is not None:
                try:
                    val = float((_as_text(m.text) or "0").strip())
                except ValueError:
                    raise
                if val == 0.0:
                    par = imp.getparent()
                    if par is not None:
                        par.remove(imp)

        # Totales en cero
        for t in root.xpath(".//dte:Totales/dte:TotalImpuestos/dte:TotalImpuesto", namespaces=NSMAP):
            try:
                val = float((t.get("TotalMontoImpuesto") or "0").strip())
            except ValueError:
                raise
            if val == 0.0:
                par = t.getparent()
                if par is not None:
                    par.remove(t)
                if par is not None and len(par) == 0:
                    gpar = par.getparent()
                    if gpar is not None:
                        gpar.remove(par)

        # UDM en mayúsculas
        for um in root.xpath(".//dte:Item/dte:UnidadMedida", namespaces=NSMAP):
            if um.text:
                um.text = _as_text(um.text).upper()

        # Trim municipios
        for mun in root.xpath(".//dte:DireccionReceptor/dte:Municipio | .//dte:DireccionEmisor/dte:Municipio", namespaces=NSMAP):
            if mun.text:
                mun.text = _as_text(mun.text).strip()

        return etree.tostring(root, encoding="utf-8", xml_declaration=False).decode("utf-8", errors="ignore")
    except Exception:
        raise
