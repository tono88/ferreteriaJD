"""NCRE: resolve the fiscal recipient from the authorized source only."""
import base64
import binascii
from copy import deepcopy
from datetime import datetime
from uuid import UUID

from lxml import etree

from .engine import Hold, one, parse

DTE = "{http://www.sat.gob.gt/dte/fel/0.2.0}"
CNO = "{http://www.sat.gob.gt/face2/ComplementoReferenciaNota/0.1.0}"


def required(root, tag):
    node = one(root, tag)
    if node is None or node.tag != (CNO if tag == "ReferenciasNota" else DTE) + tag:
        raise Hold("XML FEL incompleto o incompatible en " + tag)
    return node


def issued_xml(payloads):
    for binary in payloads:
        if not binary:
            continue
        try:
            raw = base64.b64decode(b"".join(binary.split()), validate=True)
            root = parse(raw)
            if etree.QName(root).localname != "GTDocumento":
                nested = one(root, "xml_dte")
                if nested is None or not nested.text:
                    continue
                root = parse(nested.text.strip())
        except (ValueError, binascii.Error, etree.XMLSyntaxError):
            continue
        if root.tag == DTE + "GTDocumento" and one(root, "NumeroAutorizacion") is not None:
            yield root


def origin_data(root, uid, series, number):
    doc = required(root, "DTE")
    data = required(doc, "DatosEmision")
    auth = required(required(doc, "Certificacion"), "NumeroAutorizacion")
    actual = (auth.text or "").strip().upper()
    if (not UUID(actual).int or actual != uid.strip().upper()
            or (auth.get("Serie") or "").strip().upper() != str(series).strip().upper()
            or (auth.get("Numero") or "").strip() != str(number).strip()):
        raise Hold("UUID, serie o número distintos de la factura de origen.")
    info = required(data, "DatosGenerales")
    if info.get("Tipo") not in ("FACT", "FCAM"):
        raise Hold("El XML de origen no es una factura FEL compatible.")
    stamp = info.get("FechaHoraEmision", "")
    if "T" not in stamp:
        raise Hold("Falta la fecha certificada de origen.")
    day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).date().isoformat()
    buyer = required(data, "Receptor")
    if not all((buyer.get(k) or "").strip() for k in ("IDReceptor", "NombreReceptor")):
        raise Hold("Receptor original incompleto.")
    issuer = required(data, "Emisor").get("NITEmisor", "").replace("-", "").strip().upper()
    if not issuer:
        raise Hold("Falta el emisor original.")
    return (actual, auth.get("Serie"), auth.get("Numero"), day, issuer,
            info.get("CodigoMoneda"), buyer)


def apply_original(tree, payloads, uid, series, number):
    original = None
    for root in issued_xml(payloads):
        current = origin_data(root, uid, series, number)
        if original and (original[:6] != current[:6] or
                         dict(original[6].attrib) != dict(current[6].attrib)):
            raise Hold("Los XML de origen discrepan. Conciliar antes de emitir.")
        original = current
    if not original:
        raise Hold("Recupere el XML certificado en la factura original antes de emitir la nota.")
    actual, serie, numero, day, issuer, currency, buyer = original
    data = required(tree, "DatosEmision")
    info = required(data, "DatosGenerales")
    if info.get("Tipo") != "NCRE" or not currency or info.get("CodigoMoneda") != currency:
        raise Hold("Verifique tipo de nota y moneda de la factura original.")
    if issuer != required(data, "Emisor").get("NITEmisor", "").replace("-", "").strip().upper():
        raise Hold("El emisor difiere del XML certificado.")
    ref = required(data, "ReferenciasNota")
    if ref.get("RegimenAntiguo") or ref.get("NumeroAutorizacionDocumentoOrigen", "").upper() != actual:
        raise Hold("La referencia de la nota no corresponde a la factura original.")
    before = required(data, "Receptor")
    # Copy only fiscal data. No inherited adenda or arbitrary XML extensions.
    replacement = etree.Element(DTE + "Receptor")
    for field in ("IDReceptor", "NombreReceptor", "TipoEspecial", "CorreoReceptor"):
        if buyer.get(field):
            replacement.set(field, buyer.get(field))
    address = required(buyer, "DireccionReceptor")
    replacement.append(deepcopy(address))
    data.replace(before, replacement)
    ref.attrib.update({"NumeroAutorizacionDocumentoOrigen": actual, "SerieDocumentoOrigen": serie,
                       "NumeroDocumentoOrigen": numero, "FechaEmisionDocumentoOrigen": day})
    return tree
