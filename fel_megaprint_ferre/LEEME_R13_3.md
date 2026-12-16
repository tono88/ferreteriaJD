# R13.3 · 18.0.2.8.3 · candidato para QA

Actualizar solo fel_megaprint_ferre sobre R13.2. No desinstalar ni repetir scripts SQL. Conservar copia de BD, filestore y código. Probar primero en instancia aislada con certificador simulado, sin tareas ni envíos reales. No actualizar con pedidos pendientes de sincronización. Conservar el flujo de anulación y recuperación XML de R13.2.

En facturas FACT, FCAM, FPEQ y FCAP se omite la comparación de cesta para un nuevo documento cuyo IDReceptor efectivo sea CF, C/F o vacío, sin tipo especial. No cambia las validaciones fiscales ni convierte identificaciones inválidas a CF. La misma compra recreada manualmente como un ticket nuevo de CF ya no se detecta por similitud. Conservar siempre el pedido original ante una desconexión.

Para clientes identificados se conserva el control de 24 horas. Una emisión anterior se excluye si la factura está cancelada, marcada anulada y enlazada por empresa, ambiente y UUID a una respuesta de anulación confirmada en la bitácora. Un cambio manual de estado no basta. No se modifica el historial de revisiones ni se libera el UUID o referencia original. Se conservan los bloqueos por mismo origen, por importe simultáneo y por emisión pendiente sin vincular.

65 pruebas sin red con Python y SQLite en memoria. No validado en Odoo/PostgreSQL. En QA comprobar compras CF sucesivas con UUID distintos, doble clic, dos cajas simultáneas, recuperación tras desconexión, anulación confirmada, repetición con NIT vigente, y revisión de pago separado de la anulación fiscal. Verificar saldo y conciliación antes de cerrar la sesión. No asumir que anular FEL devuelve efectivo.
