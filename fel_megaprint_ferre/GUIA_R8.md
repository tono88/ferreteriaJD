# MegaPrint JB R8 · 18.0.2.3.0

## Actualización local

Respaldar base y filestore. Conciliar las ventas pendientes antes del cambio y conservar los datos de los navegadores. Reemplazar fel_megaprint_ferre, reiniciar Odoo y actualizar FEL Megaprint desde Aplicaciones en la base QA. Verificar versión, recargar las cajas y comprobar que cada diario use pruebas y credenciales de prueba. No mezclar procesos de R7 y R8. La actualización recalcula los índices de comparación de los XML históricos en lotes de 100. Conservar las claves originales y toda la bitácora.

## Caja y contabilidad

Al validar se muestra el ticket en proceso. A los 4 segundos aparece un recordatorio si todavía no hay confirmación. Conservar la orden y evitar un segundo cobro. Si falla el PDF, consultar la factura registrada y descargarla desde Facturación. En pruebas el PDF se prepara por separado. En otros ambientes el modo rápido del diario es opcional y omite el envío automático desde el POS.

Ante una interrupción, revisar el pago en la terminal y la orden en Odoo. En Seguimiento MegaPrint usar Solo consultar sobre el intento original. Una respuesta sin XML confirmado no autoriza un nuevo envío. Si la operación no llegó al proveedor, escalar con la solicitud, el diario y la hora. Nunca borrar la reserva. El módulo no deduplica cargos bancarios.

Una solicitud sin vincular bloquea otras del mismo importe, tipo y moneda en la empresa sin caducidad. Una solicitud histórica sin importe puede bloquear todas las emisiones de ese ambiente hasta su conciliación. La comparación de facturas vinculadas usa 24 horas desde la confirmación o recuperación, agrupa descripciones normalizadas y suma cantidades y totales por descripción. La verificación fiscal del XML original sigue siendo estricta.

Dos clientes distintos pueden comprar lo mismo. Verificar físicamente la segunda venta, las referencias y pagos. Un responsable de contabilidad puede autorizar en Coincidencias MegaPrint una referencia concreta durante 5 minutos. Reintentar solo esa segunda orden. La autorización se consume al reservar. Una referencia que ya quedó en revisión no se libera por el mero paso del tiempo. Una referencia completamente nueva tras 24 horas o una venta con datos modificados puede escapar de la comparación. Las aprobaciones pendientes de versiones anteriores pueden requerir una revisión nueva.

## Rendimiento y alcance

En una copia local con Odoo 18 y PostgreSQL, 50 muestras por tamaño después del calentamiento. Se midieron identificación, búsqueda de intentos, agrupación, bloqueo por importe y comparación sin coincidencias. Se excluyen publicación contable, red, firma, certificación, PDF e interfaz. No es una comparación de velocidad contra R7.

| Líneas | Mediana | Percentil 95 |
|---|---:|---:|
| 1 | 2,50 ms | 3,37 ms |
| 25 | 5,04 ms | 6,51 ms |
| 100 | 12,27 ms | 16,14 ms |

Antes de producción validar en dos navegadores y cajas reales de prueba, medir tiempos completos y frecuencia de alertas por ventas legítimas, revisar los módulos instalados y repetir cortes y reinicios en un entorno aislado. El paquete incluye pruebas en tests/offline.py y tests/screening_offline.py. Las guías anteriores corresponden a esas versiones.
