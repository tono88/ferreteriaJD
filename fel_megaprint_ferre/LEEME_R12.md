# MegaPrint JB R12 | Odoo 18.0.2.7.0

Lea Guia-Produccion-MegaPrint-JB-R12.pdf antes de reemplazar el módulo. Los archivos GUIA_R6 a GUIA_R11 son históricos. En la primera migración use 00_diagnostico.sql y respalde las anulaciones con 01_resguardar.sql ANTES de desinstalar parches. Tras actualizar use 02_restaurar.sql y 03_verificar.sql. Desde R11 integrada con marcas correctas solo use los diagnósticos 00 y 03.

La preparación de transporte es opcional y se dispara al montar las pantallas de productos o pago y al agregar productos, limitada a una solicitud por caja cada 45 segundos. Sin sondeo en reposo. El token se solicita por operación remota, sin compartirlo entre ventas. Los índices auxiliares apoyan las búsquedas de origen y referencia según el plan de PostgreSQL. Los tiempos controles_pos y sincronizacion_odoo se registran en QA. El PDF diferido aplica la dirección de loopback IPv4 solo si la dirección predeterminada es http://localhost:8069, el puerto e interfaz son compatibles, no hay proxy_mode y no existe report.url explícito.

La versión se ensayó con Odoo y PostgreSQL aislados usando respuestas simuladas. No habilitar directamente sin completar la prueba con el certificador de ensayo y validar los flujos de cada sucursal.
