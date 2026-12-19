# MegaPrint JB R13.9 — 18.0.2.8.9 · candidata para QA

Actualización de fel_megaprint_ferre sobre R13.8. Solo cambia el reintento de una
emisión que quedó pendiente. No se quitó ni se modificó ninguna otra función:
anulaciones, notas de crédito, excepción 016, retiro de borradores, PDF, prueba de
credenciales, corte de sesiones, Seguimiento y Coincidencias quedan igual.

## Qué cambia
Antes, si la certificación fallaba, el ticket quedaba reservado y todo reintento solo
consultaba. Ahora, al validar de nuevo el mismo pedido (o confirmar el mismo borrador):

1. Se pregunta a MegaPrint por el identificador del ticket.
2. Si ya existe el documento, se recupera y se vincula. No se envía nada.
3. Si no existe, se registra de nuevo con el mismo identificador:
   - de inmediato si MegaPrint lo había rechazado (ej. NIT inválido) o si nunca hubo conexión;
   - después de 60 segundos si la respuesta anterior fue incierta (tiempo agotado, error HTTP).
4. Si MegaPrint responde 901 (ese identificador ya tiene documento), se adopta el
   documento existente. No se emite otro.

Un rechazo de MegaPrint ya no bloquea el ticket: se corrige el dato y se valida el mismo
pedido. Si el pedido ya tenía factura certificada y luego se modificó, no se reenvía.

## Reintento en el POS (corrección)
Odoo 18 guarda el pedido sin pagar como borrador con nombre "/". Al reintentar, el control
previo del POS comparaba "/" contra la referencia del ticket y rechazaba siempre con
"El ticket / ya tiene un intento FEL". Ahora toma la referencia del pedido guardado.
Sin esta corrección el reintento no llegaba a MegaPrint cuando el pedido ya se había
sincronizado como borrador (ej. tras recargar el POS o validar otro pedido).

## Bloqueos que se acotaron
- "Hay una emisión pendiente": un intento rechazado por MegaPrint, sin conexión o liberado ya
  no bloquea otras ventas. Un intento realmente incierto solo bloquea la misma venta repetida
  en la misma caja (mismo diario y mismos productos); antes bloqueaba toda venta del mismo
  tipo, moneda y total en toda la empresa.
- "Venta similar": ahora exige mismos productos y total, mismo cliente (NIT/CUI) y mismo
  diario. Antes bastaban los productos, y se bloqueaban ventas de otros clientes y de otras
  sucursales. La autorización en Coincidencias MegaPrint sigue igual.
- Las notas de crédito conservan las reglas anteriores.
- El duplicado de un mismo ticket lo sigue impidiendo el identificador del ticket y el candado
  local, no estas reglas.

## Intentos que ya estaban pendientes
- Si el pedido sigue abierto en la caja (o el borrador sigue en Odoo): al validarlo de nuevo
  se recupera el documento o se certifica, según lo que diga MegaPrint.
- Si el pedido ya no existe: en Seguimiento MegaPrint, botón nuevo "Resolver con MegaPrint"
  (responsables de contabilidad). Consulta a MegaPrint y:
  - si el documento existe, lo guarda y la fila pasa a "Sin vincular" (falta vincularlo o anularlo);
  - si no existe, la fila pasa a "Liberada": se conserva, pero deja de bloquear otras ventas
    del mismo importe. No libera mientras un primer envío pueda seguir en proceso.
- "Solo consultar" queda como estaba.

## Activación
- Al instalar o actualizar el módulo se crea el parámetro del sistema `jb.fel.reenvio` = `1`
  si no existe. El reintento y el botón "Resolver con MegaPrint" quedan activos de inmediato,
  también en producción.
- Para apagarlo: Ajustes > Técnico > Parámetros del sistema, `jb.fel.reenvio` = `0`. Las
  actualizaciones siguientes respetan ese valor. Apagado, se comporta como R13.8.
- Opcional: `jb.fel.reenvio_espera` en segundos (mínimo 30, por defecto 60).
- En ambiente de pruebas (Modo de Pruebas FEL) está siempre activo, sin importar el parámetro.

La actualización agrega dos columnas a jb_fel_log (sent_at, outcome). No borra nada.

## Lo que se comprobó en el ambiente de pruebas de MegaPrint (19/12/2026, NIT 120008122)
- registrarDocumentoUuid exitoso devuelve el UUID fiscal, sin XML.
- Reenviar el mismo identificador ya certificado: error 901, no crea otro documento
  (mismo XML y XML distinto).
- verificarDocumento: vacío si el identificador nunca llegó; con uuid si llegó.
  Para un identificador rechazado ese uuid no es un documento: retornarXML responde
  016 "No se ha encontrado un documento con el uuid enviado". Es el mismo diagnóstico
  "Consulta XML · 016 · UUID" de las notas pendientes.
- Un identificador rechazado se puede volver a usar con el documento corregido.
- IMPORTANTE: tres registros simultáneos con el mismo identificador generaron tres
  documentos. La protección 901 solo actúa cuando el primer envío ya terminó. Por eso
  se conserva el candado local por ticket y la espera de 60 segundos tras una respuesta
  incierta. No reducir esa espera sin confirmarlo con MegaPrint.
- El motor de esta versión se corrió contra ese ambiente en cuatro casos: respuesta
  perdida, rechazo corregido, sin conexión y reenvío con 901. En todos quedó un solo
  documento por ticket.

## Probado en Odoo 18 con PostgreSQL (base FerreBack, modo de pruebas, 19/12/2026)
Con la primera compilación de R13.9, contra el ambiente de pruebas de MegaPrint:
- Facturación: rechazo de MegaPrint, corrección y nueva confirmación del mismo borrador: certificada
  con la misma solicitud.
- POS: venta normal certificada; NIT inválido rechazado dos veces, cliente corregido y mismo pedido
  validado: certificada; pedido ya facturado reenviado: devuelve el mismo, sin emitir.
- POS: tres envíos simultáneos del mismo pedido: un pedido, una factura, un documento; los otros
  dos reciben "Ticket en proceso".
Lo agregado después (reintento con pedido en borrador, bloqueos acotados y botón "Resolver con
MegaPrint") está probado sin Odoo; falta repetirlo en Odoo.

## Pendiente antes de producción
1. No se pudo provocar en Odoo una respuesta perdida real; ese caso se probó con el motor
   directamente contra MegaPrint.
2. Confirmar con MegaPrint que el error 901 se comporta igual en producción.
3. Hacer respaldo de base y filestore y actualizar en ventana de mantenimiento. El reintento
   queda activo en todas las cajas al actualizar; observe primero una sola caja.

## Pruebas
python -B tests/r139_offline.py (20 pruebas nuevas). Las 92 anteriores siguen pasando
(a tests/screening_offline.py solo se le agregó la columna nueva en su tabla de prueba).
