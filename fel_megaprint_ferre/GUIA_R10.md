# MegaPrint JB R10 · 18.0.2.5.0

## Instalación en QA

Respaldar base y filestore, conciliar operaciones pendientes y dejar las cajas sin ventas en curso. Reemplazar la carpeta fel_megaprint_ferre de R9, reiniciar Odoo, actualizar FEL Megaprint desde Aplicaciones en la copia local y recargar las cajas sin borrar datos del navegador. Comprobar la versión, el indicador Pruebas y las credenciales de ensayo de cada diario. No hay cambios de esquema ni de claves respecto de R9.

## Rendimiento y seguridad del cobro

Cada nueva operación que requiere MegaPrint obtiene su propio token. Cuando la respuesta certificada ya está guardada, el reintento la valida localmente sin llamar al certificador. El módulo no conserva tokens ni sesiones HTTP para otra venta. Puede aprovechar conexiones HTTPS ya abiertas en el mismo proceso, base, ambiente y diario si el proveedor las mantiene disponibles. Mantiene hasta ocho adaptadores inactivos por proceso, excluye adaptadores con proxy y descarta los de 45 segundos o más al siguiente uso. Un error descarta el transporte. No hay reenvíos automáticos del registro.

La revisión de origen recupera también el resultado anterior. La reserva antes del envío y el registro de la autorización se siguen confirmando por separado. La factura recibe la clave, el XML y los datos fiscales juntos. Se conserva el mensaje con el XML en el historial. El PDF y las alertas siguen el flujo de R9. Continúan vigentes los procedimientos de las guías R8 y R9, incluida la revisión de coincidencias durante 24 horas.

## Medición local

Cincuenta muestras por tamaño después de cinco de calentamiento. XML sintético, sin red ni escrituras reales en base de datos. Se compararon los campos preparados para guardar, la huella fiscal, el identificador fiscal y las claves de coincidencia. Los resultados fueron equivalentes.

| Líneas | Mediana R9 | Mediana R10 |
|---|---:|---:|
| 1 | 1,175 ms | 0,816 ms |
| 25 | 12,317 ms | 5,389 ms |
| 100 | 37,295 ms | 16,626 ms |

## Comprobación después del reinicio

1. Hacer ventas de prueba distintas en un mismo diario. Separar la primera venta de las siguientes. Hacer una segunda dentro de 45 segundos y otra tras una pausa mayor. Medir hasta que Nueva orden sea utilizable. Revisar los indicadores FEL QA ms de la guía R9.
2. En odoo.log filtrar FEL QA. Transporte disponible indica que se encontró un adaptador, sin garantizar que el servidor conserve el canal. Comparar solicitarToken, solicitaFirma y registrarDocumentoUuid. Debe haber un token nuevo por operación remota. El tiempo de emisión ya incluye estas llamadas. contabilizar_lote mide la publicación base y guardar_y_nota mide la escritura y el historial.
3. Confirmar una autorización por ticket, importe pagado, estado publicado, XML, serie, número, QR, PDF, reimpresión y funcionamiento del correo según modo. Verificar notas de crédito, anulaciones y conciliación con distintos usuarios. Repetir ventas concurrentes y cortes en una copia aislada antes de desplegar.
4. Si hay fallos, conservar la orden original y consultar Seguimiento MegaPrint. Nunca borrar las reservas para desbloquear una venta. Para volver a R9, detener nuevas ventas, conciliar, restaurar la carpeta de R9, reiniciar y actualizar en QA sin revertir la bitácora.

Los tiempos de caja con R10 y los ahorros de red quedan pendientes de medición en el entorno de prueba de MegaPrint.
