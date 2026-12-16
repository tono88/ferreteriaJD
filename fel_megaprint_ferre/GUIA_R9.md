# MegaPrint JB R9 · 18.0.2.4.0

## Instalación y reversión local

1. Respaldar base y filestore. Conciliar los tickets pendientes antes del cambio. Conservar el almacenamiento del navegador.
2. Sustituir la carpeta fel_megaprint_ferre de R8 por la carpeta del ZIP en los addons locales. Reiniciar Odoo y actualizar FEL Megaprint desde Aplicaciones en la base QA. Verificar versión y recargar las cajas. Comprobar pruebas y credenciales en todos los diarios del ensayo.
3. Para volver a R8 desde R9 en QA, dejar las cajas sin operaciones, restaurar la carpeta R8, reiniciar, actualizar y recargar. Ambas versiones comparten el esquema y las claves. Conservar la bitácora actual y conciliar primero cualquier emisión en curso. Restaurar una base desactualizada puede perder reservas FEL.

## Qué cambia

En el modo rápido, el POS solicita el PDF automático después de dar al navegador la oportunidad de mostrar el recibo. Si la pantalla se omite o no llega a montarse, hay un temporizador de respaldo de 2,5 segundos desde que acaba la validación. El temporizador no detiene la caja. La descarga no se repite mientras otra de la misma factura siga activa en esa pestaña. No cerrar la pestaña antes de que empiece la descarga. Ante un fallo descargar la factura desde Facturación sin repetir el cobro.

En pruebas se usa modo rápido. Fuera de pruebas se conserva la configuración del diario. El modo estándar sigue el flujo normal de Odoo. Como en R8, activar el modo rápido omite el envío automático por correo desde el POS. Si el correo automático es imprescindible, mantener el modo estándar y validarlo antes de desplegar.

La conexión HTTP puede reutilizarse para token y registro dentro de una misma operación si el servidor lo permite. No se reutilizan tokens entre ventas. La firma utiliza otro servidor. Se conservan los tiempos de espera y la reserva previa al envío. Los avisos de espera no reenvían la venta.

Las reglas de coincidencias y recuperación de GUIA_R8.md siguen vigentes. Los clics repetidos sobre una validación en curso se ignoran sin acumular alertas. Ante falta de confirmación conservar el pedido y consultar Seguimiento MegaPrint. No volver a cobrar.

## Cómo medir sin confundir el tiempo de caja con el PDF

En modo de pruebas abrir la consola del navegador con mensajes de depuración habilitados y filtrar por FEL QA ms. Los valores son milisegundos acumulados desde la entrada a Validar, no tiempos que se deban sumar. Los marcadores del recibo y PDF se generan en el flujo rápido con descarga solicitada. No incluyen datos de cliente ni identificadores fiscales.

| Indicador | Interpretación |
|---|---|
| validation_ready | Terminaron las comprobaciones iniciales del POS |
| sync_done | Volvió la sincronización con una factura vinculada |
| receipt_mounted | Odoo montó el recibo |
| receipt_frame | Pasaron dos llamadas de animación del navegador, aproximación al primer dibujo |
| pdf_start | Inicio de la solicitud del PDF |
| pdf_done o pdf_error | Terminó la llamada de descarga o falló. No confirma que el archivo se guardara en disco |

El tiempo entre sync_done y receipt_frame permite localizar retrasos en la interfaz. Verificar también que Nueva orden sea accionable y que el carrito quede vacío. En odoo.log buscar FEL QA seguido del nombre de la operación para ver la duración individual de cada respuesta HTTP. Los tiempos de red ya forman parte de la sincronización.

## Verificación previa al despliegue

Comparar R8 y R9 en el mismo equipo, sin depuración de recursos, con las mismas opciones de PDF y red. Separar la primera venta de las posteriores. Usar ventas sintéticas distintas para no activar revisiones legítimas. Registrar mediana y percentil 95 del tiempo hasta Nueva orden. Tomar una serie suficiente antes de establecer objetivos. En vista móvil Nueva orden puede ser un elemento de texto en lugar de un botón.

Comprobar ticket completo, QR, impresora automática, omisión del recibo, descarga, reimpresión y correo en modo estándar. Probar cobro simultáneo, desconexión, reinicio y recuperación solo en QA aislada. Verificar por operación una factura publicada, un UUID fiscal, el importe correcto de pagos y la ausencia de movimientos repetidos. No usar la velocidad como criterio para omitir una confirmación fiscal.

Las pruebas locales de desarrollo utilizaron respuestas simuladas. La mejora de tiempo real debe medirse en la instalación del cliente antes de producción.
