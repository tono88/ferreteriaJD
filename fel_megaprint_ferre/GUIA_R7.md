# MegaPrint JB R7 · 18.0.2.2.0

## Instalación de prueba

Usar únicamente una copia local con pruebas FEL activas y credenciales de prueba en cada diario. Respaldar la base, conservar los tickets en curso y dejar las cajas sin operaciones durante el cambio. Reemplazar la carpeta fel_megaprint_ferre y reiniciar Odoo. En Aplicaciones actualizar el módulo FEL Megaprint antes de emitir. La actualización crea columnas, índices, permisos y el menú de revisión. Confirmar la versión y recargar las cajas sin borrar el almacenamiento del navegador.

Antes de probar revisar Seguimiento MegaPrint. Una emisión antigua sin XML ni huella comercial impide nuevas emisiones en esa empresa y ambiente hasta consultar y recuperar el original o identificarlo al reintentar exactamente el mismo documento. Si la base de simulación tiene pruebas abandonadas, usar una copia QA independiente y neutralizada. Nunca borrar el registro de intentos ni cambiar el modo para eludir un bloqueo.

## Qué hacer ante una alerta

1. Conservar el pedido, su identificador, diario, fecha y cliente. No recrear el ticket ni cobrar de nuevo. Comprobar la terminal bancaria por separado.
2. En Facturación → Seguimiento MegaPrint, buscar la solicitud original. Si figura Por verificar, usar Solo consultar. Si no hay confirmación, escalar con el identificador a MegaPrint. Un tiempo de espera agotado no autoriza un nuevo envío.
3. Si figura Sin vincular, recuperar desde el documento original sin modificarlo. Si cambió el XML fiscal, el sistema detendrá el proceso para conciliación. Si figura Vinculada, verificar factura y pago antes de reimprimir.
4. Mientras haya una emisión pendiente o sin vincular, otro documento del mismo tipo, moneda e importe queda detenido en toda la empresa, incluso si es una venta legítima. No existe autorización de excepción para ese estado.
5. Para dos compras reales con igual detalle e importe dentro de 15 minutos, un responsable contable debe comparar las referencias, artículos, clientes y comprobantes. En Facturación → Coincidencias MegaPrint puede autorizar la segunda compra. El permiso dura cinco minutos, se consume al reservar y solo corresponde al destino revisado. Reintentar el segundo documento original. Una coincidencia registrada sigue requiriendo revisión aunque pasen los 15 minutos.

## Alcance

La identidad original se conserva sin caducidad en la bitácora. La detección de otra referencia compara descripción, cantidad y total de las líneas sin depender del orden, la hora o la sucursal. No identifica todas las ventas reconstruidas con datos distintos o creadas por primera vez después de la ventana. No cubre cargos bancarios, otros emisores, bases independientes ni restauraciones que pierdan la bitácora. Las coincidencias nunca transfieren un UUID fiscal entre ventas.

Antes de producción probar en Odoo y PostgreSQL con dos sesiones reales, credenciales de prueba, recuperación de un XML antiguo, permisos de contabilidad, reinicio y recuento de facturas, pedidos, cobros, inventario y autorizaciones. Las pruebas automatizadas emplean transporte simulado, SQLite y bloqueos de proceso.
