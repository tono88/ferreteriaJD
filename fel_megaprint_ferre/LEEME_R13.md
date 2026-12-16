# MegaPrint JB R13 | 18.0.2.8.0

Candidata para ensayo en Odoo 18. Consulte Guia-Produccion-MegaPrint-JB-R13.pdf.
Actualice fel_megaprint_ferre. Nunca desinstale el módulo principal para actualizarlo.
Si ya migró a R12 y verificó el histórico, conserve corte, bitácora y marcas. No repita el resguardo ni la restauración inicial.
Si tiene parches antiguos, siga la ruta A de la guía antes de cambiar el código. Respalde y verifique las anulaciones antes de retirar extensiones.

La recuperación contable requiere un responsable de Contabilidad, confirmar vigencia en el portal, UUID previo y XML coincidente. No permite forzar una factura sin autorización.
En anulaciones revise el XML y el estado en MegaPrint. El PDF por sí solo no demuestra la anulación.
No se admiten banderas externas para saltarse FEL ni registros HTTP completos.

43 pruebas aisladas sin red. Pendiente validar la actualización, el POS y la integración con el certificador en pruebas antes de usar en producción.
