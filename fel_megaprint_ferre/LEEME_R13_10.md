# MegaPrint JB R13.10 — 18.0.2.8.10

Actualización sobre R13.9. Un solo cambio: quién resuelve el aviso de "Venta similar" en el POS.

## Qué cambia
"Venta similar" aparece cuando el mismo cliente (NIT/CUI) compra los mismos productos por el
mismo total en la misma caja dentro de 24 horas. Hasta R13.9 solo un responsable de
Contabilidad podía autorizarla, desde Coincidencias MegaPrint.

Ahora, en el POS, la confirma el propio cajero:
1. Al validar, aparece: "Este cliente ya tiene una factura igual en esta caja (Orden …).
   Si es OTRA compra, presione Validar de nuevo para facturarla. Si es la misma venta, ya
   está facturada: no la repita."
2. Si valida de nuevo el mismo pedido dentro de 10 minutos, se factura.
3. Queda registrado en Coincidencias MegaPrint, con el cajero como responsable.

No se envía nada a MegaPrint hasta la segunda validación. Si el pedido cambia (cliente o
productos) o es otro pedido, el aviso vuelve a aparecer.

## Lo que no cambia
- Facturación (facturas hechas fuera del POS): sigue autorizando Contabilidad.
- Notas de crédito: mismas reglas.
- "Hay una emisión pendiente" (un intento incierto de la misma venta): no se confirma con un
  segundo clic; se resuelve validando el pedido original o con "Resolver con MegaPrint".
- Consumidor Final: nunca se revisa por venta similar.

## Parámetro del sistema `jb.fel.similar_pos`
- `1` o sin crear (por defecto): el cajero confirma validando de nuevo.
- `0`: autoriza Contabilidad, como en R13.9.
- `no`: no se revisa venta similar en el POS. Sin este aviso, si una cajera repite por error
  una venta que ya se facturó, se emite una segunda factura real.

## Instalación
Mismo procedimiento: detener el servicio, reemplazar la carpeta, actualizar el módulo con
--stop-after-init y arrancar. No cambia nada de la pantalla del POS; no hace falta recargarlo.

## Pruebas
python -B tests/r139_offline.py (27 pruebas; 7 nuevas de este cambio). Las 92 anteriores siguen
pasando. Este cambio aún no se ha probado dentro de Odoo.
