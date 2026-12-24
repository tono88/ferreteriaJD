# Histórico por centro y almacén · Odoo 18 Community

Descomprima la carpeta `bb_historico_centros` dentro del directorio de addons, reinicie el servicio de Odoo y actualice la lista de aplicaciones en modo desarrollador. Busque **Histórico por centro y almacén** quitando el filtro «Aplicaciones» e instale el módulo.

Abra **Facturación → Informes → Histórico por centro y almacén**. Seleccione la empresa, el período y, si corresponde, el plan analítico utilizado para identificar centros. Descargue el Excel. El usuario requiere acceso contable al menú y permiso de lectura de las operaciones incluidas. El asistente utiliza las reglas de acceso del usuario.

## Cómo leer el archivo

- **Resultado y Apuntes**. Resultado por centro en moneda de la empresa. La distribución del plan elegido tiene prioridad. Para ingresos y costo directo de documentos de venta, las líneas sin distribución pueden usar el almacén del producto en POS o el previsto en el pedido comercial cuando la evidencia es unívoca. Los asientos de cierre del POS sin detalle atribuible quedan pendientes. Los gastos sin evidencia de consumo también quedan pendientes. El detalle indica el criterio usado y permite conciliar cada apunte por su ID. Una coincidencia exacta de nombre entre un almacén y una cuenta analítica agrupa sus importes. Revise esa correspondencia.
- **Actividad por almacén**. Resume recepciones y devoluciones vinculadas a órdenes a su precio neto de compra y ventas POS sin impuestos por almacén y moneda. Las compras sin importe calculable y las entregas directas se pueden revisar en Inventario. Las operaciones en monedas diferentes tienen filas independientes. Este resumen es operativo.
- **Compras**. Líneas de órdenes confirmadas en el período y su almacén previsto. Las cantidades recibidas y facturadas son acumuladas a la fecha en que se ejecuta la consulta.
- **Inventario**. Líneas de movimientos finalizados por fecha efectiva. Las recepciones de órdenes anteriores aparecen en el mes de recepción. Las cantidades son físicas y se expresan en la unidad base del producto. Los traslados muestran origen y destino. Los trayectos con tránsito pueden tener dos movimientos. La referencia de la orden y el documento de origen permiten rastrearlos.
- **Ventas POS**. Ventas pagadas, cerradas o facturadas con su caja, almacén por producto, ticket y factura. Las devoluciones conservan el signo de la línea. Se busca primero el almacén del ticket original. Cuando falta, se considera el despacho completado del mismo producto si procede de un único almacén y cubre toda la cantidad del ticket.
- **Lectura**. Empresa, período, zona horaria y reglas aplicadas.

Use las flechas de filtro de Excel para ver un almacén o documento concreto. El archivo contiene una empresa por ejecución. La marca de intercompañía se basa en los socios de las otras empresas autorizadas al usuario. Una celda vacía indica que la operación no pudo identificarse como intercompañía con ese criterio.

Para verificar el caso de producción de Planta 4, seleccione Bloquera y diciembre de 2026. Busque `BL/WH/IN/00193` en Inventario y compare el almacén previsto con el destino de los 84 m³ de arena. La relación ubicación–almacén usa el catálogo vigente al emitir el reporte. Para el cierre mensual, compare TOTAL EMPRESA con las cuentas de ingresos, costo y gastos publicados del mismo período e investigue las líneas pendientes antes de usar la utilidad por centro.

