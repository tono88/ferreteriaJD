# MegaPrint JB R13.2 · 18.0.2.8.2

Candidato para QA sobre R13.1. No desplegar hasta validar en Odoo. Se actualiza únicamente fel_megaprint_ferre. No desinstalar módulos ni repetir los scripts de migración. No contiene credenciales de producción.

## Cambios

En la factura registrada, Anular FEL abre una ventana con factura, autorización y motivo obligatorio. Volver descarta el asistente. La confirmación usa el flujo de anulación existente. Si la factura ya tenía motivo, revisarlo antes de enviar. La nota de crédito requiere su propio motivo de anulación.

En facturas y POS, si el registro llega sin XML, se consulta la misma solicitud. Solo cuando la consulta exitosa sigue sin XML ni UUID se permiten dos consultas adicionales, con pausas de 350 y 850 ms y presupuesto de inicio de 4 s desde la primera consulta. El tiempo de red puede superar ese presupuesto. Si hay UUID se usa la descarga verificada existente. No hay reenvío automático de registro, firma o anulación. No se repiten rechazos, XML contradictorios ni errores de red. Un token por operación. Logs de Odoo en INFO por identificador de solicitud con registro_sin_xml, sin_xml y xml_recibido.

Si sigue pendiente, conservar la venta, no volver a cobrar, no borrar datos del navegador y no recrear el ticket. Verificar en Seguimiento MegaPrint y consultar la misma solicitud. Si se recupera el XML, completar el mismo documento o el pedido original y comprobar vinculación. Una anulación incierta requiere conciliación antes de cualquier otra acción.

## Validación local pendiente

1. En una copia aislada sin salida a producción, respaldar base, filestore y módulo anterior. Desactivar correo y tareas, comprobar pruebas FEL en todas las compañías y usar exclusivamente credenciales de pruebas. Resolver primero la telemetría de la instalación. No habilitar destinos externos de telemetría para probar.
2. Con Odoo local detenido, reemplazar la carpeta en el addons_path de QA. Actualizar con el ejecutable de esa instancia usando -d BASE_QA -u fel_megaprint_ferre --stop-after-init --no-http --max-cron-threads=0. Confirmar versión 18.0.2.8.2 y ausencia de errores de carga antes de iniciar.
3. Con certificador simulado o de pruebas, comprobar apertura y cancelación de ventana, motivo vacío y válido, XML de anulación y estado final. Revisar que solo el responsable de contabilidad pueda anular.
4. Probar factura y POS con respuesta inmediata, XML tardío, corte tras registro y reinicio. Probar dos cajas, doble clic y reanudación del pedido con el mismo UUID. Exigir una sola emisión por ticket y una sola autorización vinculada. Comparar tiempos de caja. Si falla, detener QA y restaurar el conjunto respaldado.
5. Los ensayos sin conexión se ejecutan con python -B tests/ARCHIVO.py para offline, transport_offline, screening_offline, r13_offline, r132_offline y wizard_offline. No sustituyen una prueba del navegador ni del registro de Odoo.
