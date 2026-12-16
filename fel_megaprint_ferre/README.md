# MegaPrint integrado para Ferretería JB · Odoo 18 · 18.0.2.0.1

**Candidato para una copia de ensayo. No instalar directamente en producción.** Actualiza el módulo técnico fel_megaprint_ferre. Requiere fel_gt_ferre, su localización y point_of_sale. No sustituye el formato del ticket ni las plantillas de informes.

## Diagnóstico del 14 de diciembre de 2026

En el portal se consultó Aplicaciones con Instalado y los términos FEL o MegaPrint. Se observaron 16 fichas. Se contrastaron los nombres con los manifiestos del repositorio tono88/ferreteriaJD. El portal no permite deducir de las fichas el hash exacto desplegado. El archivo principal leído en GitHub tenía el blob 32dd39a92b18e891991f6ea28b0d11991bce96e6. También se cotejaron los archivos de bloqueo, saneamiento, anulación, notas, generador y correlativo. Base local de desarrollo 17104a1. No se consultaron credenciales, registros de red reales ni los libros de MegaPrint o SAT. No se cuantificaron duplicados.

| Componente observado | Tratamiento |
|---|---|
| FEL Guatemala | Conservar el generador fel_gt_ferre |
| FEL Megaprint | Actualizar este mismo módulo |
| Account FEL Megaprint Post Bypass | Retirar. No se admite contabilizar solo por encontrar un campo con datos |
| FEL Megaprint – Anulación (Patch) | Integrar anulación, marca histórica y PDF |
| FEL Megaprint Sanitize v3 | Integrar antes de la firma, sin modificar requests.post globalmente |
| Ferreteria FEL NC and Annulment QA Fix | Integrar origen de NC y datos certificados para anulación |
| Megaprint FEL Block Post Until Certification (Safe) | Retirar el disparo desde write y la espera activa |
| Megaprint FEL Prueba segura de credenciales | Integrar la prueba QA |
| Ticket FEL POS, código interno, correlativo POS, QR, reporte de factura, encabezado, factura por defecto e Invoice Report Brand Exact | Conservar los ocho módulos de presentación. Comprobar impresión y correo en ensayo |

El flujo anterior calcula uuid5 a partir de factura.id en models/account.py, función certificar_megaprint. Si verificarDocumento falla, registra la excepción y sigue a firma y registro. La gestión de respuesta ocurre después del POST y no cubre un timeout en ese POST. Un flush no confirma la transacción. Si el proveedor autoriza y falla la devolución o el registro del pago, Odoo puede revertir la factura. Al reconstruirla cambia el ID y MegaPrint puede recibir otra solicitud. Es una ruta de fallo comprobable en código, no una atribución de cada incidencia.

Odoo 18 local ya bloquea validateOrder durante la ejecución y usa un UUID único por pedido. En _generate_pos_order_invoice llama a _post antes de aplicar pagos. El bloqueo antiguo intercepta write(state=posted) además de action_post. La base anterior también certifica en action_post. La multiplicidad de entradas complica la recuperación aunque no demuestra por sí sola dos registros exitosos.

## Garantía y límites

* Punto único en _post para los documentos que requiere_certificacion('megaprint') indique. Revisar diarios con usuario pero sin generar_fel, importes cero, facturas especiales y otros certificadores antes de migrar.
* Clave por empresa, ambiente, operación y UUID del pedido. En QA se incluye el nombre de la base para separar clones de la misma empresa. Otro índice protege la referencia POS o la cotización vinculada. En facturas de escritorio se usa el ID del asiento, por lo que recrear un borrador con otro ID equivale a otra operación. Anulación usa el UUID fiscal original.
* Bloqueo transaccional por clave. Tras la firma, la reserva se confirma en un cursor independiente antes del registro. No se confirma la venta a medias. La bitácora no tiene claves foráneas a filas sin confirmar. Dimensionar el pool para cursores auxiliares. Respaldar y restringir el acceso a jb_fel_log, que conserva XML fiscal.
* La primera reserva de una operación nueva habilita un único intento de registro. Los intentos posteriores solo recuperan por la misma clave, con espera entre consultas, o reutilizan el XML confirmado. Un UUID sin XML exige recuperar el XML. Se coteja DatosEmision completo, incluidos receptor, productos, impuestos y total. Se excluyen la adenda y la firma digital del cálculo. No se verifica criptográficamente la firma SAT.
* Si se corta después de reservar pero antes del envío, o hay rechazo, el intento queda bloqueado. Se prioriza no duplicar. No hay desbloqueo automático ni reemisión ante ausencia de respuesta. Las consultas se realizan al reintentar el pedido o desde el panel, sin tarea programada. Si cambia FechaHoraEmision, el documento también queda en revisión.
* El control depende de conservar la bitácora y la identidad de venta. Una venta nueva con otro UUID y otra referencia sin cotización común, un cambio de compañía o ambiente, restaurar una copia desactualizada u otro emisor externo quedan fuera de la garantía. No cambiar de ambiente con operaciones pendientes. No protege cobros procesados independientemente por un terminal bancario.
* El saneamiento heredado elimina Frase 4 e impuestos en cero. Revisar con el responsable fiscal los casos de exención antes de usarlo. Los PDF se solicitan por separado. Ante anulación incierta consultar a MegaPrint, nunca repetir automáticamente.

## Migración de ensayo

1. Usar una copia aislada y desechable con nombre qa_jb_*, sin cron, correo ni salida a endpoints reales. Respaldar base, filestore y código anterior. Activar pruebas_fel con credenciales de ensayo. Mantener sin configurar jb.fel.live_db. Nunca copiar credenciales reales a QA.
2. Antes del corte conciliar todos los pendientes, incluidas ventas fuera de línea, facturas borrador, devoluciones y sesiones abiertas. La primera inicialización registra máximos de account_move y pos_session en jb_fel_cutover. Bloquea emisiones históricas y sesiones anteriores. Cerrar sesiones y abrir nuevas al terminar. Una orden antigua rescatada en otra sesión requiere conciliación previa.
3. Con el código anterior, resguardar las marcas de anulación antes de desinstalar. Ejecutar en la copia y conservar el conteo.

~~~sql
CREATE TABLE jb_backup_annul_v2 AS
SELECT id, company_id, firma_fel FROM account_move WHERE fel_annulled IS TRUE;
SELECT count(*) FROM jb_backup_annul_v2;
~~~

4. En Aplicaciones comprobar los nombres técnicos y retirar primero ferreteria_fel_nc_annul_qa_fix_ferre o su variante sin sufijo si estuviera activa. Después retirar account_fel_megaprint_post_bypass_fixed_ferre, megaprint_fel_block_post_safe_ferre, fel_megaprint_sanitize_v3_ferre, megaprint_fel_credentials_test_ferre y fel_megaprint_annul_patch_ferre. Revisar dependencias antes de confirmar. No desinstalar fel_megaprint_ferre ni fel_gt_ferre. No permitir operaciones durante la transición.
5. Reemplazar únicamente el directorio fel_megaprint_ferre, reiniciar en frío y actualizar con odoo-bin -d qa_jb_fel -u fel_megaprint_ferre --stop-after-init --no-http --max-cron-threads=0 usando la configuración aislada. Confirmar que no haya dos copias en addons_path. Restaurar las marcas en la copia sin usuarios conectados y comparar con el conteo anterior.

~~~sql
UPDATE account_move m SET fel_annulled=true
FROM jb_backup_annul_v2 b WHERE b.id=m.id AND b.company_id=m.company_id
AND b.firma_fel IS NOT DISTINCT FROM m.firma_fel;
SELECT count(*) FROM account_move WHERE fel_annulled IS TRUE;
~~~

6. Ejecutar python -B tests/offline.py desde el módulo. En odoo shell de la copia actualizada, con pruebas_fel activo, ejecutar exec(open('/ruta/fel_megaprint_ferre/tests/qa_ledger.py', encoding='utf8').read()). La prueba deja una fila sintética y fuerza colisiones controladas. Ejecutar también las pruebas Odoo de credenciales con --test-tags /fel_megaprint_ferre. Validar permisos por compañía.
7. En QA simular corte justo después de registrar, pérdida de internet antes de firmar, caída tras guardar XML, dos cajas, reintento tras recarga, devolución, nota de crédito, anulación, pedido por cotización y venta sin FEL. Confirmar con el certificador una sola autorización por venta y en Odoo un único pedido, pago, movimiento de stock y factura. Verificar serie, número, QR, XML, PDF y correlativo. Probar que dos ventas distintas del mismo importe se procesen.
8. No habilitar emisión real hasta validar contrato de respuestas con MegaPrint y aprobar la conciliación. El parámetro jb.fel.live_db exige el nombre exacto de la base para emisión o anulación fuera de pruebas. No es un cortafuegos para consultas. Para revertir sin envíos externos restaurar juntos los respaldos. Si hubo algún envío, preservar primero la bitácora más reciente, detener cajas y conciliar antes de restaurar o reactivar el código anterior.

## Operación y conciliación

Cajero — Conservar el pedido original y el comprobante. No volver a cobrar, borrar el almacenamiento del navegador ni crear otra venta. Informar caja, hora, referencia y solicitud FEL al supervisor.

Contabilidad → Seguimiento MegaPrint — Por verificar permite Solo consultar en emisiones. Sin vincular indica que existe respuesta pero falta la transacción local. Volver a sincronizar el mismo pedido con los mismos datos para recuperar el XML. Vinculada indica enlace local. Una anulación incierta o un rechazo definitivo requieren revisión humana. No borrar reservas para desbloquear la caja.

Para incidencias previas, cruzar exportaciones de MegaPrint y Odoo por UUID fiscal, fecha y hora de Guatemala, NIT, establecimiento, total y detalle. Si existe el antiguo ID de factura, la solicitud se reconstruye con uuid.uuid5(uuid.NAMESPACE_OID, str(id)). Una coincidencia por total y hora no prueba duplicación. Separar DTE autorizados sin asiento, múltiples autorizaciones de una venta y borradores sin autorización. No anular masivamente ni recertificar pendientes a ciegas.

## Evidencia de verificación R5 · 14 de diciembre de 2026

Se verificó la coincidencia de los archivos Python, XML y CSV con el módulo cargado en R5. El ejecutor QA se entrega por separado. R3 completó la actualización en una copia local. R5 usó esa copia con Odoo 18, PostgreSQL y los servicios de prueba de MegaPrint. La prueba de concurrencia en la base admitió una sola reserva. Pasaron también 17 pruebas del motor y 5 de integración simulada sin red.

| Flujo | Importe | Firma | Registro | Consulta | Recuperación XML | Autorización de pruebas recuperada |
|---|---:|---:|---:|---:|---:|---|
| Factura | Q224 | 1 | 1 | 1 | 1 | D4DABF96-8B8D-4535-82C7-E3ACAB9089F8 |
| POS | Q336 | 1 | 1 | 1 | 1 | 5FB4FE4A-29C6-4410-AAE3-6BE4E56E711C |

El ensayo descartó la respuesta tras recibir la autorización, revirtió el intento local y repitió la operación. Se recuperó el mismo UUID en cada flujo. Se comprobó un asiento de factura por clave y, en POS, un pago tras repetir la generación. Hubo dos solicitudes de token por flujo. Al terminar se revirtieron las ventas y pagos locales. La bitácora independiente y los DTE de QA permanecen, por lo que estas entradas pueden aparecer sin vincular.

R4 recibió FEL_RCP321. Solo el ejecutor R5 omitió la frase tipo 2, escenario 1, en sus documentos sintéticos antes de firmar. El conector de este ZIP conserva la frase 2. No trasladar el cambio de ensayo a la empresa. El conector contiene las rutas de ambos ambientes y no incluye el filtro de red exclusivo de QA del ejecutor. Aislar la copia antes de cualquier prueba manual.

Quedan pendientes las pruebas en navegador con recarga y doble clic, el cierre de caja, productos con inventario, las notas de crédito, anulaciones y la validación del perfil fiscal real. R5 no demuestra protección si se crea otro pedido con UUID y referencia distintos.
