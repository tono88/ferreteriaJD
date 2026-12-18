# R13.7 - autorización especial de notas de crédito pendientes (016)

Reemplaza R13.5 o R13.6. No contiene excepciones con IDs fijos ni cambios de credenciales.

## Uso
1. Realice respaldo de base, filestore y código. Pause las ventas, cierre/sincronice el POS, detenga Odoo y sustituya exclusivamente fel_megaprint_ferre; actualice el módulo existente. No desinstale módulos. Arranque Odoo al terminar.
2. En Ajustes > Usuarios y compañías > Grupos, localice FEL: autorizar notas pendientes (016). Agregue únicamente responsables autorizados. Este permiso implica Responsable de contabilidad; no se asigna automáticamente a usuarios.
3. Abra el nuevo borrador de nota y pulse Confirmar. Si existe una única solicitud previa de NCRE pendiente con error de consulta XML 016, mismo origen fiscal, diario, empresa, ambiente e importe y borrador anterior identificable, se mostrará la advertencia. Quien no tenga el permiso recibe el mensaje de bloqueo.
4. Compruebe MegaPrint y SAT. El error 016 no confirma la ausencia de certificación. Si decide asumir ese riesgo residual, pulse Aceptar riesgo y certificar y confirme el aviso. También puede autorizar desde Coincidencias MegaPrint.
5. No cree una tercera nota si la nueva solicitud queda pendiente. Consulte ambas referencias en Seguimiento MegaPrint. Si se confirma un duplicado, concilie y anule mediante FEL.

## Garantías del flujo
La aprobación se registra con usuario, fecha, referencia anterior y nueva, UUID original, importe, huella del XML y ambiente. Caduca a los cinco minutos y se consume atómicamente con la reserva de la emisión. Se comprueba que el usuario posee el grupo y que la anterior sigue sin autorización justo antes de reservar. Se conserva toda la bitácora. Si el contenido cambia, la autorización anterior no aplica. No se permite repetir un mismo pedido o nota, encadenar nuevas excepciones ni aprobar múltiples solicitudes pendientes. No afecta facturas de venta, POS, validación XML, tokens o anulaciones. La consulta del original sin autorización y el control de concurrencia siguen vigentes. No garantiza que el certificador no confirme tardíamente el intento anterior.

## Pruebas
En la copia local desechable Odoo 18 con certificador simulado se verificaron apertura de advertencia sin emisión, denegación al retirar el grupo, aceptación administrativa, contabilización con una sola llamada registrarDocumentoUuid, conservación del intento previo y bloqueo del segundo uso. Las regresiones de coincidencias normales, receptor fiscal, anulación y transporte se ejecutan offline. No se usaron credenciales productivas ni se conectó con MegaPrint.
