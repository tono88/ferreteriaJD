# R13.5 · 18.0.2.8.5
Actualización de fel_megaprint_ferre sobre R13.4. No desinstalar módulos, borrar solicitudes ni cambiar credenciales.

## Alcance
La NCRE de MegaPrint usa el receptor fiscal del XML de la factura original, incluida su dirección, tipo especial y correo si consta. Usa la fecha de emisión original en el complemento y conserva la fecha y el motivo de la nota. No renombra contactos ni corrige la ficha contable, los informes o el destinatario del correo en Odoo. Verificar esos datos antes de enviar cualquier PDF. Si un contacto se reutilizó para personas distintas, separar y revisar sus saldos con contabilidad.

Lee los adjuntos locales documento_xml_fel y resultado_xml_fel. Contrasta UUID, serie, número, emisor, moneda, empresa, estado y vínculo. No verifica criptográficamente la firma del adjunto. Si falta el XML, usar Recuperar XML certificado FEL sobre la factura original y comprobar el receptor. Si hay discrepancias detenerse. No sustituir el adjunto con un documento de otro folio.

## Instalación
1. Pausar ventas y verificar sincronización de cajas. Respaldar base, filestore y código anterior. Mantener el respaldo de código fuera de addons.
2. Sustituir únicamente la carpeta fel_megaprint_ferre durante mantenimiento. No ejecutar los SQL de migraciones previas. Actualizar el módulo existente con todos los procesos Odoo de la instancia detenidos.
3. Verificar que el registro de carga no muestre fallos del módulo y que la versión instalada sea 18.0.2.8.5. Iniciar el servicio, revisar Seguimiento MegaPrint y recargar los clientes.
4. Ante error de actualización mantener la pausa y restaurar el conjunto correspondiente al respaldo. Si hubo emisión externa, conciliarla antes de volver a operar.

## Pendientes
La actualización no libera intentos anteriores. Si un XML cambió, conservar el borrador. Solicitar al certificador el estado definitivo por identificador de solicitud y UUID de origen. El código 016 de consulta por sí solo no permite reemitir. Si existe autorización, recuperar y conciliar el documento. Si se confirma rechazo definitivo, tramitar la resolución controlada con evidencia antes de otro intento. No modificar la bitácora por SQL.

## Pruebas
En la carpeta del módulo ejecutar por separado con python -B los archivos tests/*offline.py. En Odoo local 18 se simuló el certificador para Q5 y Q10 sin conexión a MegaPrint. El simulador no valida la aceptación fiscal. En la copia local también se reportó como ausente blk_partner_duplicate_bank_patch.
