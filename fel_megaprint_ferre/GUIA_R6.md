# MegaPrint JB R6 · 18.0.2.1.0

## Guía de caja

| Qué aparece | Qué hacer |
| --- | --- |
| Procesando o esperando confirmación | Mantener la pantalla abierta. No volver a cobrar, quitar Factura ni crear otra orden. |
| Factura sin confirmar | Anotar número de ticket, caja y hora. Conservar la sesión y los datos del navegador. Al recuperar la conexión, comprobar la orden y pedir a contabilidad que revise Seguimiento MegaPrint. |
| PDF pendiente | Buscar la factura publicada y descargar o imprimir desde Facturación. No repetir la venta. |
| Configuración del cajero incompleta | Revisar el ingreso por empleado y el límite de descuento. No sustituir al empleado por otra identidad. |
| Error tras usar tarjeta | Revisar primero la respuesta de la terminal y la orden. La protección FEL no revierte ni deduplica cargos del banco. |

## Seguimiento para contabilidad

Desde Facturación → Seguimiento MegaPrint, buscar el ticket, UUID, solicitud, factura o diario. Comprobar primero la empresa y la columna Pruebas.

- **Vinculada.** Verificar la factura y el pago antes de entregar una copia.
- **Por verificar.** Usar Solo consultar. Si no hay respuesta, conservar el original y escalar a MegaPrint con la solicitud. La consulta no emite otro DTE.
- **Sin vincular.** La autorización existe y la transacción local pudo seguir en curso o revertirse. Esperar a que termine y actualizar la lista. Si continúa así, verificar el XML y recuperar desde la misma factura o sincronizar el mismo pedido sin cambiar sus datos. Consultar no contabiliza por sí solo.
- **Datos distintos o ticket perdido.** Conciliar manualmente. No editar la bitácora ni cambiar credenciales, fecha, líneas o diario para forzar el envío.
- **Anulación incierta.** Confirmar el estado directamente con el certificador antes de actuar. No repetir la anulación.

## Instalación de ensayo desde R5

1. Usar únicamente la copia local QA. Revisar y sincronizar pedidos pendientes antes de cerrar el POS. Respaldar base, filestore y carpeta actual.
2. Detener el servicio Odoo local. Sustituir la carpeta fel_megaprint_ferre completa en addons. Conservar fel_gt_ferre y point_of_sale. No activar extensiones antiguas de certificación.
3. Arrancar el servicio, entrar a la base QA y actualizar FEL Megaprint desde Aplicaciones. Confirmar versión 18.0.2.1.0. Abrir de nuevo el POS después de actualizar los recursos. No borrar el almacenamiento del navegador.
4. Verificar Modo de Pruebas FEL, diario de ventas, credenciales QA y resultado QA del botón de prueba. Nunca usar credenciales reales en la copia.
5. Ensayar una factura manual y un pedido POS con un servicio ficticio y consumidor final. Comprobar una autorización vinculada por operación, un pago en el POS y un PDF válido. Medir desde Validar hasta el recibo y por separado hasta la descarga.
6. Probar desconexión en una copia controlada, consultar antes de reintentar y cotejar el mismo UUID. Verificar dos ventas legítimas iguales consecutivas. Revisar impresión, notas de crédito, cierre y devoluciones antes de evaluar despliegue.

## Alcance

El PDF diferido está activo en pruebas. Fuera de QA se debe habilitar por diario en «POS FEL · PDF después del cobro». Omite el envío automático de Odoo durante el cobro. La descarga posterior solicita el PDF en modo manual. El correo, si se necesita, se envía desde Facturación. No modifica el cobro de tarjetas.

Se conserva la clave de R5. Una solicitud reservada se consulta o recupera sin volver a registrarla. Si la reserva ocurrió antes de un corte y el proveedor no recibió el documento, se necesita conciliación. Una factura fiscalmente idéntica en el mismo diario y ambiente puede bloquearse mientras otra igual siga sin vincular. No se asocian por importe. Cambiar datos o crear otra venta con nuevos identificadores puede impedir reconocer un duplicado.

Las pruebas automáticas de R6 son locales y simuladas. No equivalen a un ensayo integral de esta versión contra PostgreSQL, navegador y MegaPrint.
