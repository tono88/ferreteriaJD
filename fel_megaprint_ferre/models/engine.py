"""One irreversible dispatch per business key. No dependency on an Odoo transaction."""
import hashlib
import os
from contextlib import contextmanager
from threading import Lock
import logging
from time import monotonic, sleep
import re
import json
import uuid

from lxml import etree
import requests


class Hold(Exception):
    """Stop processing. Never interpret an ambiguous answer as permission to issue."""


class PendingXML(Hold):
    """Only a successful lookup with no available XML may be polled."""


class Rejected(Hold):
    """The certifier answered the registration with an explicit error. No document was issued."""


class Confirm(Hold):
    """Nothing was sent. The cashier may confirm by validating the same order again."""


# MegaPrint: "El uuid emisor está asociado a un documento". The request id already
# has a certified document, so the registration was refused instead of duplicated.
ALREADY_ISSUED = "901"
# retornarXML: no document exists for that uuid.
NOT_FOUND = "016"


def never_sent(exc):
    """True only when no connection was established, so nothing reached the certifier."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(exc, requests.ConnectionError) or isinstance(exc, requests.Timeout):
        return False
    from urllib3.exceptions import NewConnectionError
    seen = exc
    for _ in range(6):
        if isinstance(seen, NewConnectionError):
            return True
        inner = getattr(seen, "reason", None)
        if inner is None and getattr(seen, "args", None) and isinstance(seen.args[0], BaseException):
            inner = seen.args[0]
        if inner is None:
            return False
        seen = inner
    return False


def check_environment(db, test, live_db):
    if not test and (not db or db.lower().startswith(("qa_jb_", "ferreback")) or live_db != db):
        raise Hold("Conexión real deshabilitada para esta base.")


def identity(company, test, operation, source):
    seed = json.dumps(["jb.fel.v2", company, bool(test), operation, source])
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed)).upper()


def parse(data):
    if isinstance(data, str):
        data = data.encode()
    root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    if root.getroottree().docinfo.doctype:
        raise Hold("XML con DTD.")
    return root


def one(root, name):
    nodes = root.xpath("descendant-or-self::*[local-name()=$name]", name=name)
    if len(nodes) > 1:
        raise Hold("Respuesta ambigua.")
    return nodes[0] if nodes else None


def value(root, name):
    node = one(root, name)
    return (node.text or "").strip() if node is not None else ""


def fingerprint(xml, annul=False):
    return _fingerprint_root(parse(xml), annul)


def _fingerprint_root(root, annul=False):
    node = one(root, "DatosGenerales" if annul else "DatosEmision")
    if node is None:
        raise Hold("Faltan los datos fiscales.")
    if annul:
        node.attrib.pop("FechaHoraAnulacion", None)

    def pack(el):
        return [el.tag, sorted(el.attrib.items()), (el.text or "").strip(),
                [pack(c) for c in el if isinstance(c.tag, str)]]
    return hashlib.sha256(json.dumps(pack(node)).encode()).hexdigest()


def sale_keys(xml, *, with_consumer=False):
    """Screening only. Never substitute these keys for fiscal verification."""
    from decimal import Decimal, InvalidOperation

    def number(raw):
        try:
            n = Decimal(raw)
            if not n.is_finite() or abs(n.adjusted()) > 24 or len(n.as_tuple().digits) > 28:
                raise Hold("Importe fuera de rango.")
            return str(n.normalize()) if n else "0"
        except InvalidOperation:
            raise Hold("Importe FEL inválido.") from None

    def hashed(parts):
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    data = one(parse(xml), "DatosEmision")
    if data is None:
        raise Hold("Falta el detalle de la venta.")
    info = one(data, "DatosGenerales")
    buyer = one(data, "Receptor")
    if info is None or buyer is None or not info.get("Tipo") or not info.get("CodigoMoneda"):
        raise Hold("Faltan datos para revisar duplicados.")
    amount = "/".join([info.get("Tipo"), info.get("CodigoMoneda"), number(value(data, "GranTotal"))])
    # Aggregate exact decimal quantities and line totals, independent of scan order.
    # This screening key must never be used for the certified XML comparison.
    from decimal import localcontext
    import unicodedata
    groups = {}
    with localcontext() as ctx:
        ctx.prec = 96
        for line in data.xpath("./*[local-name()='Items']/*[local-name()='Item']"):
            parts = {}
            for child in line.iterdescendants():
                if not isinstance(child.tag, str):
                    continue
                tag = etree.QName(child).localname
                if tag in ("Descripcion", "Cantidad", "Total"):
                    if tag in parts:
                        raise Hold("Respuesta ambigua.")
                    parts[tag] = (child.text or "").strip()
            desc = " ".join(unicodedata.normalize("NFKC", parts.get("Descripcion", "")).casefold().split())
            qty, total = groups.get(desc, (Decimal(0), Decimal(0)))
            groups[desc] = (qty + Decimal(number(parts.get("Cantidad", ""))),
                            total + Decimal(number(parts.get("Total", ""))))
        items = sorted((desc, number(qty), number(total)) for desc, (qty, total) in groups.items())
    if not items:
        raise Hold("Documento sin líneas.")
    basket = "v8:" + hashed([amount, items])
    keys = amount, basket, hashed([basket, sorted(buyer.attrib.items())])
    if not with_consumer:
        return keys
    # This is the effective DTE recipient, not the editable partner master.
    # Never treat CUI, foreign IDs, or a missing XML attribute as anonymous.
    recipient = buyer.get("IDReceptor")
    consumer = (info.get("Tipo") in ("FACT", "FCAM", "FPEQ", "FCAP")
                and recipient is not None and recipient.strip().upper() in ("", "CF", "C/F")
                and not (buyer.get("TipoEspecial") or "").strip())
    return keys + (consumer,)


def validate(xml, digest):
    root = parse(xml)
    auth = one(root, "NumeroAutorizacion")
    if auth is None or not (auth.get("Serie") or "").strip() or not (auth.get("Numero") or "").strip():
        raise Hold("Autorización incompleta.")
    try:
        uid = str(uuid.UUID(value(root, "NumeroAutorizacion"))).upper()
    except ValueError:
        raise Hold("UUID fiscal inválido.") from None
    if _fingerprint_root(root) != digest:
        raise Hold("El DTE recibido no coincide con la venta.")
    return uid


def credit_origin(xml):
    data = one(parse(xml), "DatosEmision")
    ref = one(data, "ReferenciasNota") if data is not None else None
    raw = ref.get("NumeroAutorizacionDocumentoOrigen", "") if ref is not None else ""
    try:
        key = uuid.UUID(raw.strip())
        if not key.int:
            raise ValueError
        return str(key).upper()
    except ValueError:
        raise Hold("Nota de crédito sin UUID válido de la factura original. Revise el vínculo FEL.") from None


def diagnostic_label(exc):
    # Store only allowlisted labels, never raw provider text or customer data.
    if isinstance(exc, requests.Timeout):
        return "Tiempo de espera agotado"
    if isinstance(exc, requests.RequestException):
        return "Conexión sin confirmar"
    if isinstance(exc, PendingXML):
        return "XML pendiente"
    if not isinstance(exc, Hold):
        return "Respuesta inválida"
    if getattr(exc, "fel_label", None):
        return exc.fel_label
    if str(exc).startswith("Cambió el documento"):
        return "El XML cambió tras el intento original"
    if re.fullmatch(r"HTTP [0-9]{3}\.", str(exc)):
        return str(exc)
    return "Validación FEL sin confirmar"


def check_reply(root, operation, secrets=()):
    # The outer status refers to the call. estado_documento has its own status.
    status = root.xpath("./*[local-name()='tipo_respuesta']")
    if len(status)>1:
        raise Hold("Respuesta ambigua en " + operation)
    codes, details = [], []
    for element in root.iter():
        if not isinstance(element.tag,str):
            continue
        tag = etree.QName(element).localname.lower()
        if tag not in ("cod_error","desc_error","codigo_error","descripcion_error","descripcion_errores"):
            continue
        text = " ".join((element.text or "").split())
        if not text:
            continue
        for secret in secrets:
            if secret:
                text=text.replace(secret,"[oculto]")
        text=re.sub(r"<.*?>|[a-zA-Z0-9_./+=-]{25,}|[0-9]{8,}","[oculto]",text)
        (codes if tag.startswith("cod") else details).append(text[:350])
    if codes or details or (status and (status[0].text or "").strip()!="0"):
        msg=" · ".join((codes[:1]+details[:2])) or "Sin confirmación"
        refused = operation == "registrarDocumentoUuid" and codes and ALREADY_ISSUED not in codes
        error = (Rejected if refused else Hold)(operation+" · "+msg)
        error.fel_codes = list(codes)
        error.fel_operation = operation
        phase = {"registrarDocumentoUuid":"Registro", "retornarXML":"Consulta XML",
                 "verificarDocumento":"Verificación", "solicitaFirma":"Firma"}.get(operation, "MegaPrint")
        code = codes[0] if codes and re.fullmatch(r"[0-9]{1,6}", codes[0]) else "sin código"
        terms = " ".join(details).lower()
        category = next((label for word, label in (
            ("receptor", "receptor"), ("consumidor final", "consumidor final"),
            ("fecha", "fecha"), ("origen", "documento origen"), ("impuesto", "impuesto"),
            ("total", "total"), ("uuid", "UUID"), ("firma", "firma")
        ) if word in terms), "respuesta del certificador")
        error.fel_label = " · ".join((phase, code, category))
        raise error


def checked_xml(xml, uid):
    if uid:
        try:
            expected = str(uuid.UUID(uid)).upper()
        except (ValueError, TypeError, AttributeError):
            raise Hold("UUID no válido en la respuesta.") from None
        if not xml or value(parse(xml), "NumeroAutorizacion").upper() != expected:
            raise Hold("La autorización no coincide con el XML. Conciliar.")
    return xml


# Lease only a transport, never the Session, credentials, headers or cookie jar.
# Exclusive checkout avoids sharing mutable adapters between in-flight calls.
_idle = {}
_idle_lock = Lock()
_MAX_IDLE = 8
_IDLE_SECONDS = 45


@contextmanager
def transaction_http(db, journal, test):
    key = (os.getpid(), db, journal, bool(test))
    now = monotonic()
    with _idle_lock:
        expired = [_idle.pop(k)[1] for k, (stamp, _) in list(_idle.items())
                   if k[0] != key[0] or now - stamp >= _IDLE_SECONDS]
        cached = _idle.pop(key, None)
    for old in expired:
        old.close()
    with requests.Session() as session:
        if cached:
            session.adapters["https://"].close()
            session.mount("https://", cached[1])
        if test:
            logging.getLogger(__name__).info("FEL QA transporte disponible=%s", bool(cached))
        yield session
        # Exceptions discard the entire session. Do not retain proxy credentials.
        adapter = session.adapters["https://"]
        if not adapter.proxy_manager:
            session.adapters.pop("https://")
            with _idle_lock:
                previous = _idle.pop(key, None)
                _idle[key] = (monotonic(), adapter)
                evicted = _idle.pop(next(iter(_idle))) if len(_idle) > _MAX_IDLE else None
            for item in (previous, evicted):
                if item:
                    item[1].close()


class Client:
    def __init__(self, test, user, password, *, http=None):
        self.test = test
        self.http = http if http is not None else requests
        self.api = "https://%s.ifacere-fel.com/api/" % ("dev2.api" if test else "apiv2")
        self.signer = "https://%sapi.soluciones-mega.com/api/" % ("dev." if test else "")
        self.headers = {"Content-Type": "application/xml"}
        token = value(self.call("solicitarToken", "SolicitaTokenRequest",
                                usuario=user, apikey=password), "token")
        if not token:
            raise Hold("No se obtuvo token.")
        self.headers["Authorization"] = "Bearer " + token

    def call(self, endpoint, tag, key=None, **fields):
        body = etree.Element(tag, **({"id": key} if key else {}))
        for name, data in fields.items():
            etree.SubElement(body, name).text = etree.CDATA(data) if name == "xml_dte" else data
        host = self.signer if endpoint == "solicitaFirma" else self.api
        start = monotonic()
        response = self.http.post(host + endpoint, headers=self.headers.copy(),
                                 data=etree.tostring(body, encoding="UTF-8", xml_declaration=True),
                                 timeout=getattr(self, "_poll_timeout", (4, 20)), allow_redirects=False)
        if self.test:
            logging.getLogger(__name__).info("FEL QA %s %.0f ms", endpoint, 1000 * (monotonic() - start))
        if not 200 <= response.status_code < 300:
            raise Hold("HTTP %s." % response.status_code)
        if len(response.content) > 16 * 1024 * 1024:
            raise Hold("Respuesta demasiado grande. Revisar el intento original.")
        root=parse(response.content)
        if endpoint!="solicitarToken":
            check_reply(root,endpoint,[self.headers.get("Authorization","").removeprefix("Bearer ")])
        return root

    def recover(self, key, *, initial=False):
        # The caller already reserved the request or acquired the query throttle.
        # No new token, signature, registration, or annulment inside this loop.
        logger = logging.getLogger(__name__)
        start = monotonic()
        delays = (0, 0.35, 0.85) if initial else (0,)
        for attempt, delay in enumerate(delays, 1):
            if delay:
                remaining = 4.0 - (monotonic() - start) - delay
                if remaining < 0.5:
                    break
                sleep(delay)
                self._poll_timeout = (min(0.8, remaining / 2), min(1.6, remaining / 2))
            try:
                xml = self._lookup_xml(key)
            except PendingXML:
                logger.info("FEL solicitud=%s consulta=%d sin_xml ms=%.0f",
                            key, attempt, 1000 * (monotonic() - start))
            else:
                logger.info("FEL solicitud=%s consulta=%d xml_recibido ms=%.0f",
                            key, attempt, 1000 * (monotonic() - start))
                return xml
            finally:
                if delay:
                    del self._poll_timeout
        raise PendingXML("XML pendiente. Espere 15 segundos y consulte la misma operación en Seguimiento MegaPrint.")

    def _lookup_xml(self, key):
        result = self.call("verificarDocumento", "VerificaDocumentoRequest", key)
        check_reply(result,"verificarDocumento")
        xml = value(result, "xml_dte")
        uid = value(result, "uuid")
        if not xml and uid:
            xml = self.download(uid)
        if not xml:
            raise PendingXML("Sin XML confirmado. Solo se permiten consultas.")
        return checked_xml(xml, uid)

    def status(self, key):
        """Certified XML for this request id, or None when MegaPrint holds no document for it.

        Observed in the test environment (2026-12-19): an id that never arrived returns
        no estado_documento; a rejected id returns a uuid that retornarXML answers with
        016; a certified id returns the fiscal uuid. Anything else stays unconfirmed.
        """
        result = self.call("verificarDocumento", "VerificaDocumentoRequest", key)
        xml = value(result, "xml_dte")
        uid = value(result, "uuid")
        if not xml and not uid:
            return None
        if not xml:
            try:
                xml = self.download(uid)
            except Hold as exc:
                if (getattr(exc, "fel_operation", None) == "retornarXML"
                        and getattr(exc, "fel_codes", None) == [NOT_FOUND]):
                    return None
                raise
        return checked_xml(xml, uid)

    def download(self, uid):
        reply = self.call("retornarXML", "RetornaXMLRequest", uuid=uid)
        check_reply(reply,"retornarXML")
        xml = value(reply, "xml_dte")
        if not xml or value(parse(xml), "NumeroAutorizacion").upper() != uid.upper():
            raise Hold("XML ajeno o incompleto.")
        return xml


_UNREAD = object()


def execute(log, client, key, xml, annul=False, query_only=False, *, previous=_UNREAD,
            resend=False, wait=60):
    """resend=True: a pending emission is settled with MegaPrint instead of staying blocked.

    MegaPrint refuses a second registration of a request id that already has a document
    (901), but only once the first one has finished: simultaneous registrations of the same
    id each produced a document in the test environment. So a pending request is first
    looked up, and it is registered again only when the previous attempt is known to be
    over (explicit rejection, connection never opened, or `wait` seconds elapsed).
    """
    digest = fingerprint(xml, annul)
    if previous is _UNREAD:
        previous = log.lookup(key)
    send = True
    if previous:
        old_digest, result = previous
        retry = bool(resend) and not annul and not result
        if digest != old_digest and not retry:
            raise Hold("Cambió el documento. Conciliar el intento original.")
        if result:
            if not annul:
                validate(result, digest)
            return result
        if annul:
            raise Hold("Anulación sin confirmar. Consultar al certificador.")
        if retry:
            client = client() if callable(client) else client
            result = client.status(key)
            if result:
                # The certified document belongs to the content of the first attempt.
                validate(result, old_digest)
                if digest != old_digest:
                    raise Hold("Este pedido ya tiene una factura certificada con sus datos originales. "
                               "Deshaga el cambio en el pedido y valide de nuevo para recuperarla.")
                send = False
            else:
                log.may_resend(key, wait)
        else:
            log.claim_query(key)
            client = client() if callable(client) else client
            result = client.recover(key)
            send = False
    else:
        if query_only:
            raise Hold("Sin intento registrado. No se emitió.")
        client = client() if callable(client) else client
    if send:
        signed = value(client.call("solicitaFirma", "FirmaDocumentoRequest", key,
                                   xml_dte=xml), "xml_dte")
        if not signed or fingerprint(signed, annul) != digest:
            raise Hold("Firma ausente o documento alterado.")
        # This write commits independently BEFORE the sole irreversible HTTP call.
        if previous:
            log.resend(key, digest)
        else:
            log.reserve(key, digest)
        if annul:
            reply = client.call("anularDocumentoXML", "AnulaDocumentoXMLRequest", key,
                                xml_dte=signed)
            check_reply(reply,"anularDocumentoXML")
            result = str(uuid.UUID(value(reply, "uuid"))).upper()
            # Keep the signed request and a sanitized response for audit.
            for node in reply.iter():
                if isinstance(node.tag, str) and etree.QName(node).localname.lower() in (
                        "token", "usuario", "apikey", "clave", "authorization", "password"):
                    node.clear()
            log.annul_files = (signed, etree.tostring(reply, encoding="unicode"))
        else:
            mark = getattr(log, "outcome", None)
            try:
                reply = client.call("registrarDocumentoUuid", "RegistraDocumentoRequest", key,
                                    xml_dte=signed)
                check_reply(reply,"registrarDocumentoUuid")
            except Rejected:
                if mark:
                    mark(key, "rechazado")
                raise
            except Hold as exc:
                issued = (getattr(exc, "fel_operation", None) == "registrarDocumentoUuid"
                          and ALREADY_ISSUED in (getattr(exc, "fel_codes", None) or ()))
                if not (resend and issued):
                    raise
                reply = None
            except requests.RequestException as exc:
                if mark and never_sent(exc):
                    mark(key, "sin_conexion")
                raise
            if reply is None:
                # The id already has a document: adopt it, never issue another one.
                result = client.status(key)
                if not result:
                    raise Hold("MegaPrint indica que esta solicitud ya tiene un documento pero aún no lo entrega. "
                               "Espere un minuto y valide de nuevo este mismo pedido.")
            else:
                if not value(reply, "xml_dte"):
                    logging.getLogger(__name__).info("FEL solicitud=%s registro_sin_xml uuid_presente=%s",
                                                     key, bool(value(reply, "uuid")))
                result = checked_xml(value(reply, "xml_dte") or client.recover(key, initial=True),
                                     value(reply, "uuid"))
    uid = result if annul else validate(result, digest)
    log.finish(key, uid, result)
    return result


# Anonymous HEADs only. Take a distinct adapter so a late warm-up can never
# evict a transport that has already processed a sale.
_prepared = {}


def prepare_transport(db, journal, test):
    key = (os.getpid(), db, journal, bool(test))
    now = monotonic()
    with _idle_lock:
        for k in list(_prepared):
            if now - _prepared[k] >= _IDLE_SECONDS:
                del _prepared[k]
        if key in _prepared or len(_prepared) >= 32:
            return False
        if key in _idle and now - _idle[key][0] < _IDLE_SECONDS:
            return False
        _prepared[key] = now
    hosts = ("dev2.api.ifacere-fel.com", "dev.api.soluciones-mega.com") if test else (
        "apiv2.ifacere-fel.com", "api.soluciones-mega.com")
    try:
        with requests.Session() as session:
            for host in hosts:
                with session.head("https://" + host + "/", timeout=(3, 2),
                                  auth=lambda request: request, allow_redirects=False):
                    session.cookies.clear()
            adapter = session.adapters["https://"]
            if adapter.proxy_manager:
                return False
            with _idle_lock:
                previous = _idle.get(key)
                if previous and previous[0] >= now:
                    return False
                if not previous and len(_idle) >= _MAX_IDLE:
                    return False
                _idle[key] = (monotonic(), session.adapters.pop("https://"))
            if previous:
                previous[1].close()
            return True
    except (requests.RequestException, OSError):
        return False
