# Distribuidora JB · MegaPrint R13.1 · Odoo 18

Versión 18.0.2.8.1 de fel_megaprint_ferre. Esta guía sustituye la secuencia del PDF de R13 para la base distribuidorajb con versión 18.0.1.2.2 y sin corte previo. Si ya existe jb_fel_cutover, deténgase. La actualización conserva el corte y no reconstruye la lista de candidatas anteriores.

## 1. Antes del cambio

Mantenga a los usuarios fuera del sistema, incluidos POS, integraciones y tareas. Confirme en cada dispositivo que no existen pedidos pendientes de sincronizar. La base no permite ver las ventas que siguen únicamente en un navegador. No borre su almacenamiento. Revise los borradores históricos con Contabilidad. No intente volver a emitir los documentos con UUID.

Guarde una copia nueva de la base y filestore tras los cierres de Mayoreo y Puerto, además del código y /etc/demoblock.conf. Compruebe la restauración. Si el servicio atiende otras bases, coordine la interrupción y verifique la compatibilidad del código compartido. Mantenga la versión anterior fuera de addons_path.

Desde el repositorio con la carpeta completa de R13.1, compruebe que la versión es 18.0.2.8.1.

```bash
cd /opt/demoblock/odoo-custom-addons/ferreteriaJD
grep version fel_megaprint_ferre/__manifest__.py
sudo -u postgres psql -X -v ON_ERROR_STOP=1 -d distribuidorajb < fel_megaprint_ferre/00_diagnostico.sql
```

La tabla jb_backup_annul_v2 ya existe en esta instalación y contenía 57 marcas. No repita 01_resguardar.sql. Si cambió el histórico o falta el respaldo, detenga el cambio. No ejecute 02_restaurar.sql si las marcas coinciden. Nunca cambie directamente el saldo, estado o identificador de una sesión.

## 2. Actualizar primero

Detenga el servicio antes de sustituir la carpeta. No mezcle versiones. Tras copiar R13.1, ejecute en la misma terminal de Bash.

```bash
sudo systemctl stop demoblock
actualizar_fel_jb() {
  sudo -u demoblock /opt/demoblock/odoo18-venv/bin/python3 /opt/demoblock/demoblock/odoo-bin -c /etc/demoblock.conf -d distribuidorajb -u fel_megaprint_ferre --stop-after-init --no-http --max-cron-threads=0
}
actualizar_fel_jb && echo 'Actualización finalizada'
sudo -u postgres psql -X -v ON_ERROR_STOP=1 -d distribuidorajb < fel_megaprint_ferre/04_sesiones.sql
```

Compruebe el registro de carga. Deben figurar 57 protegidas, 57 coincidentes y 57 anuladas. Si nada cambió desde el último diagnóstico, las únicas sesiones pendientes son 420, 429 y 432, todas candidatas sin fecha de aprobación ni apertura. Los saldos de referencia son -0.26, 4305.00 y 9480.49 respectivamente. Si cambia la lista, hay operaciones o alguna candidata falta, no continúe. No altere las tablas para forzar la admisión.

## 3. Retirar parches

Habilite solo el acceso administrativo a Odoo y mantenga las tareas suspendidas. Desde Aplicaciones, modo desarrollador, quite el filtro de aplicaciones y desinstale una por una las siguientes extensiones instaladas. Si Odoo propone retirar otro componente, cancele y revise la dependencia.

1. ferreteria_fel_nc_annul_qa_fix
2. account_fel_megaprint_post_bypass_fixed_ferre
3. megaprint_fel_block_post_safe_ferre
4. fel_megaprint_sanitize_v3_ferre
5. megaprint_fel_credentials_test_ferre
6. fel_megaprint_annul_patch_ferre

Conserve fel_gt_ferre, fel_megaprint_ferre, POS, reportes, ticket, QR y módulos bancarios. Detenga la instancia administrativa y repita actualizar_fel_jb. Revise 03_verificar.sql y 04_sesiones.sql antes de habilitar las sesiones.

## 4. Aprobar solo una vez

Solo si los responsables confirmaron que los dispositivos no tienen tickets sin sincronizar y las tres sesiones coinciden, con Odoo detenido ejecute este bloque. El valor offline_checked=True declara que se hizo esa comprobación. El comando no inspecciona los navegadores.

```bash
sudo -u demoblock /opt/demoblock/odoo18-venv/bin/python3 /opt/demoblock/demoblock/odoo-bin shell -c /etc/demoblock.conf -d distribuidorajb --no-http --max-cron-threads=0 <<'PY'
if env.cr.dbname != 'distribuidorajb':
    raise RuntimeError('Base incorrecta')
ids = env['pos.session']._jb_approve_empty([420,429,432], offline_checked=True)
env.cr.commit()
print('Sesiones habilitadas', ids)
PY
sudo -u postgres psql -X -v ON_ERROR_STOP=1 -d distribuidorajb < fel_megaprint_ferre/04_sesiones.sql
```

El resultado esperado es [420, 429, 432]. La aprobación no abre ni cierra cajas. Compruebe la fecha de aprobación y la apertura aún vacía. La apertura debe realizarse desde el POS habitual con el efectivo realmente contado. Revise con Contabilidad los -Q0.26 de Prefabricados. No use el saldo heredado como conteo físico.

## 5. Verificación y salida

Compruebe los 16 diarios y sus establecimientos, la empresa y los adjuntos históricos. Configure jb.fel.live_db únicamente en producción con el nombre exacto distribuidorajb. No use credenciales de producción en una copia. Inicie el servicio con acceso restringido y verifique el registro de carga. Recargue cada POS y compruebe la hora del dispositivo. Pruebe primero en QA y luego observe una venta legítima en una sola caja. Compare pedido, pago, asiento y UUID antes de abrir el resto.

Si falla una validación, conserve el pedido original. No repita el cobro ni cree otra venta. Revise Seguimiento MegaPrint y el portal. Si aún no hubo operaciones nuevas ni envíos, puede restaurar conjuntamente código, configuración, base y filestore. Si hubo un posible envío, concilie con MegaPrint antes de restaurar.
