"""Run in odoo shell on a disposable QA database after committing the upgrade.
Uses real cursors, no HTTP, no accounting records. Keeps the synthetic audit row.
"""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from odoo.addons.fel_megaprint_ferre.models.operations import Journal
from odoo.addons.fel_megaprint_ferre.models.engine import Hold, identity


def run(env):
    if not env.cr.dbname.startswith("qa_jb_") or not env.company.pruebas_fel:
        raise RuntimeError("Requiere una base desechable qa_jb_* y compañía en pruebas.")
    j = env["account.journal"].search([("company_id","=",env.company.id)],limit=1)
    assert j
    src = "test/" + str(uuid4())
    key = identity(env.company.id, True, "Prueba", src)
    log = Journal(env, env.company.id, True, "Prueba", src, src, j.id)

    def worker(i):
        try:
            log.reserve(key,"synthetic")
            return 1
        except Hold:
            return 0

    with env.registry.cursor() as outer:
        with ThreadPoolExecutor(4) as pool:
            winners = sum(pool.map(worker,range(8)))
        outer.rollback()
    assert winners == 1 and log.lookup(key) == ("synthetic",None)
    log.claim_query(key)
    try:
        log.claim_query(key)
    except Hold:
        pass
    else:
        raise AssertionError("La segunda consulta inmediata debió bloquearse")
    auth = str(uuid4())
    log.finish(key,auth,"simulated")
    assert log.lookup(key) == ("synthetic","simulated")
    print("OK: reserva única, persistencia, espera y recuperación",key)


if "env" in globals():
    run(env)
