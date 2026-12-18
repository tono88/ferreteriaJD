# MegaPrint JB R13.8 — 18.0.2.8.8

Actualización del módulo integrado fel_megaprint_ferre desde R13.7.
No instalar ni desinstalar otros addons, no borrar tablas, no ejecutar scripts SQL de corte,
no cambiar credenciales ni el ambiente FEL. Hacer un respaldo completo con filestore,
preservar la versión anterior del código y trabajar en ventana de mantenimiento.

## Retirar borrador sustituido
1. Actualizar el módulo (no basta reiniciar el servicio). En Aplicaciones, buscar
   FEL Megaprint y pulsar Actualizar; verificar versión 18.0.2.8.8.
2. Ir a Facturación > Coincidencias MegaPrint.
3. Para Puerto, identificar exactamente la revisión cuya referencia anterior es
   move/9316 y la nueva es move/9349. Nota nueva RPUEV1/2026/0002, Q10.
4. Pulsar **Retirar borrador sustituido** y confirmar el aviso.
5. Verificar que 9316 desaparece del listado normal de Notas de crédito.
   El menú **Notas FEL retiradas** (permiso especial) mantiene el documento
   original y registra la revisión, responsable y fecha del retiro.
6. Seguimiento MegaPrint conserva las dos solicitudes originales. Si la anterior
   llega a mostrar una autorización, no emitir otra nota: conciliar y gestionar
   la anulación fiscal del duplicado según el caso.

## Alcance
- Solo funciona para notas de crédito con excepción 016 ya utilizada, misma empresa,
  diario, moneda, importe, cliente y factura original, y una sustituta realmente
  registrada y fiscalmente autorizada en el ledger.
- No envía solicitudes a MegaPrint, no anula ni elimina documentos, no modifica
  asientos y no convierte el error 016 en un rechazo definitivo.
- Retiro manual e irreversible por la UI. Registro original y sus líneas bloqueados
  para edición, duplicación, confirmación, cancelación y eliminación; incluso llamadas RPC.
- La lista estándar de notas de crédito excluye los retirados. Otras vistas,
  enlaces directos y reportes personalizados pueden seguir mostrando estos borradores;
  se identifican mediante el aviso de retiro y sus campos de auditoría.
- Conserva íntegramente las protecciones de R13.7 (la solicitud anterior sigue
  participando en la detección de duplicados). No autoriza nuevas emisiones adicionales.
- Si la sustituta no está confirmada, si la solicitud anterior tiene autorización
  o cambia su diagnóstico, o si no coinciden los documentos, el retiro se rechaza.

## Pruebas
Prueba local Odoo 18, base aislada QA, credenciales ficticias, red bloqueada,
certificación simulada. No se hicieron solicitudes fiscales reales.
Verificar además en copia de producción antes de desplegar. No se requiere una venta
real para verificar el retiro.
