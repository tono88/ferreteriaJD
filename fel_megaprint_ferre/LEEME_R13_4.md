# R13.4 candidata para QA · 18.0.2.8.4

Actualización del módulo existente fel_megaprint_ferre sobre R13.3. No desinstalar módulos. No cambiar credenciales ni borrar registros. No hay que ejecutar archivos SQL para instalar.

## Alcance

Las NCRE nuevas con referencia FEL válida se comparan por UUID de origen. Una pendiente con el mismo origen impide otra emisión, incluso de otro importe, hasta conciliar. Si está vinculada, sigue la revisión de coincidencias de líneas e importe en la ventana existente. Una solicitud antigua sin origen guardado conserva los controles conservadores por importe y contenido. Una nueva nota requiere referencia UUID FEL, por lo que no se habilitan referencias de régimen antiguo. No se alteran las reglas fiscales ni se sustituye CF por el NIT actual. Los bloqueos de reemisión de la misma solicitud siguen vigentes.

Seguimiento muestra el primer diagnóstico disponible y el último de solicitudes pendientes. Solo se guardan categorías y códigos numéricos cortos para evitar exponer datos. No se reconstruye el rechazo histórico. El primer diagnóstico puede corresponder a una consulta posterior si el intento es anterior a la actualización. No modificar el documento para forzar otro envío.

## Ensayo

1. En una copia aislada con salida real bloqueada, usar una base qa_jb_* y modo de pruebas. Hacer respaldo de código, base y filestore. Detener los procesos Odoo de la copia y sustituir el directorio completo.
2. Con el Python y configuración del entorno QA ejecutar odoo-bin -c CONFIG_QA -d BASE_QA -u fel_megaprint_ferre --stop-after-init --no-http --max-cron-threads=0. Verificar la versión y la vista Seguimiento antes de iniciar las cajas de prueba. La actualización crea columnas e índice en jb_fel_log. No mezclar procesos de ambas versiones.
3. Ejecutar desde el módulo los archivos tests/*offline.py con python -B por separado. Las simulaciones no sustituyen una prueba de Odoo con PostgreSQL y el certificador de pruebas.
4. Ensayar dos descuentos iguales en diferentes facturas QA, doble clic en un mismo borrador, cambio de fecha tras respuesta incierta, dos cajas concurrentes, recuperación y consulta. Comprobar identificadores, auxiliares y saldo. Probar CF y NIT sin asumir aceptación fiscal. Si falla, detener la copia y restaurar el respaldo completo de QA.
5. Para Puerto, 05_notas_diagnostico.sql es opcional y solo lee. Comparar con el portal del certificador por autorización de la factura original y fechas de las tres notas. No emitir otra ni borrar intentos pendientes. Un 016 de consulta no acredita rechazo definitivo. No utilizar los borradores históricos para esquivar el corte de migración.
