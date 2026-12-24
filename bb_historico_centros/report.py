import base64
from collections import defaultdict
from datetime import datetime, time, timedelta
from io import BytesIO

import pytz
import xlsxwriter

from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.float_utils import float_compare


PENDING = "Pendiente de identificar"
TYPES = {
    "income": "Ingresos", "income_other": "Ingresos",
    "expense_direct_cost": "Costo de ventas", "expense": "Gastos",
    "expense_depreciation": "Gastos",
}


class Sheet:
    def __init__(self, book, name, headers, widths, formats):
        self.page = book.add_worksheet(name)
        self.formats = formats
        self.columns = len(headers)
        self.page.write_row(0, 0, headers, formats["header"])
        for col, width in enumerate(widths):
            self.page.set_column(col, col, width)
        self.page.freeze_panes(1, 1)
        self.page.set_row(0, 28)
        self.row = 1

    def add(self, *values):
        if self.row >= 1048576:
            raise UserError("Se excedió la capacidad de Excel. Seleccione un período más corto.")
        for col, value in enumerate(values):
            fmt = self.formats["number"] if isinstance(value, (float, int)) else None
            self.page.write(self.row, col, value, fmt)
        self.row += 1

    def finish(self):
        self.page.autofilter(0, 0, max(self.row - 1, 1), self.columns - 1)


class History(models.TransientModel):
    _name = "bb.history.wizard"
    _description = "Histórico por centro y almacén"

    company_id = fields.Many2one("res.company", string="Empresa", required=True,
                                 default=lambda self: self.env.company)
    date_from = fields.Date(string="Desde", required=True,
                            default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="Hasta", required=True, default=fields.Date.context_today)
    plan_id = fields.Many2one("account.analytic.plan", string="Plan de centros")
    export_file = fields.Binary(attachment=False, readonly=True)
    filename = fields.Char(readonly=True)

    def _rows(self, model, domain):
        records = self.env[model]
        last_id = 0
        while True:
            batch = records.search(domain + [("id", ">", last_id)], order="id", limit=500)
            if not batch:
                break
            yield from batch
            last_id = batch[-1].id

    def _datetime_domain(self, field):
        zone = pytz.timezone(self.env.context.get("tz") or self.env.user.tz or "America/Guatemala")
        def midnight(day):
            return zone.localize(datetime.combine(day, time.min)).astimezone(pytz.UTC).replace(tzinfo=None)
        return [(field, ">=", midnight(self.date_from)), (field, "<", midnight(self.date_to + timedelta(days=1)))]

    def _local(self, stamp):
        if not stamp:
            return ""
        return fields.Datetime.context_timestamp(self, stamp).strftime("%Y-%m-%d %H:%M")

    def _warehouse(self, loc, warehouses):
        # The operating warehouse can differ from the picking type (e.g. Planta 4).
        path = (loc.parent_path or "").strip("/").split("/")
        for part in reversed(path):
            found = warehouses.get(int(part)) if part else None
            if found:
                return found[0] if len(found) == 1 else PENDING
        return loc.warehouse_id.name if loc.warehouse_id.company_id == self.company_id else PENDING

    def _purchase(self, orders, movements, warehouses, other_partners, activity):
        company = [("company_id", "=", self.company_id.id)]
        lines = self._rows("purchase.order.line", company + [
            ("order_id.state", "in", ["purchase", "done"]), ("display_type", "=", False)
        ] + self._datetime_domain("order_id.date_approve"))
        for line in lines:
            po = line.order_id
            orders.add(po.name, self._local(po.date_approve), po.partner_id.display_name,
                       "Sí" if po.partner_id.commercial_partner_id.id in other_partners else "",
                       line.product_id.display_name, po.picking_type_id.warehouse_id.name or PENDING,
                       line.product_qty, line.product_uom.name, line.price_subtotal, po.currency_id.name,
                       line.qty_received, line.qty_invoiced)
        for ml in self._rows("stock.move.line", company + [("state", "=", "done"),
                ("picking_id", "!=", False)] + self._datetime_domain("picking_id.date_done")):
            src, dst = ml.location_id, ml.location_dest_id
            move = ml.move_id
            original = move.origin_returned_move_id
            pol = move.purchase_line_id or original.purchase_line_id
            po = pol.order_id
            if src.usage == "supplier":
                kind = "Entrega directa" if dst.usage == "customer" else "Recepción"
            elif dst.usage == "supplier":
                kind = "Devolución a proveedor"
            elif src.usage in ("internal", "transit") and dst.usage in ("internal", "transit"):
                kind = "Traslado"
            else:
                continue
            picking = ml.picking_id
            wh_from = self._warehouse(src, warehouses) if src.usage == "internal" else ""
            wh_to = self._warehouse(dst, warehouses) if dst.usage == "internal" else ""
            purchase_value = None
            if pol and pol.product_qty and kind in ("Recepción", "Devolución a proveedor"):
                qty = ml.product_uom_id._compute_quantity(ml.quantity, pol.product_uom, round=False)
                purchase_value = po.currency_id.round(qty * pol.price_subtotal / pol.product_qty)
                wh = wh_to
                if kind == "Devolución a proveedor":
                    purchase_value = -purchase_value
                    wh = wh_from
                activity[(wh or PENDING, po.currency_id.name)]["receipts"] += purchase_value
            movements.add(self._local(picking.date_done), kind, picking.name, po.name or "",
                          picking.origin or "", ml.product_id.display_name, src.complete_name,
                          dst.complete_name, wh_from, wh_to,
                          po.picking_type_id.warehouse_id.name or "", ml.quantity_product_uom,
                          ml.product_id.uom_id.name,
                          "Sí" if po.partner_id.commercial_partner_id.id in other_partners else "",
                          original.picking_id.name or "", purchase_value, po.currency_id.name or "")

    def _pos_origin(self, line, warehouses):
        source = line.refunded_orderline_id or line
        if "stock_location_name" in source._fields and source.stock_location_name:
            return source.stock_location_name.strip() or PENDING, "Línea del ticket"
        siblings = source.order_id.lines.filtered(lambda row: row.product_id == source.product_id)
        if source.qty <= 0 or any(row.qty < 0 for row in siblings):
            return PENDING, "Sin despacho unívoco"
        moves = source.order_id.picking_ids.filtered(lambda p: p.state == "done").move_line_ids
        deliveries = moves.filtered(lambda m: m.product_id == source.product_id
                                    and m.location_dest_id.usage == "customer")
        names = {self._warehouse(m.location_id, warehouses) for m in deliveries}
        delivered = sum(deliveries.mapped("quantity_product_uom"))
        if len(names) == 1 and not float_compare(delivered, sum(siblings.mapped("qty")),
                                                 precision_rounding=source.product_uom_id.rounding):
            return names.pop(), "Entrega completa vinculada"
        return PENDING, "Sin despacho unívoco"

    def _delivery_cost(self, line):
        order = line.order_id
        siblings = order.lines.filtered(lambda row: row.product_id == line.product_id)
        if len(siblings) != 1 or not line.qty:
            return None, ""
        moves = order.picking_ids.filtered(lambda p: p.state == "done").move_ids.filtered(
            lambda m: m.product_id == line.product_id and m.company_id == self.company_id and
            (m.location_dest_id.usage == "customer" if line.qty > 0 else m.location_id.usage == "customer"))
        refs = ", ".join(moves.picking_id.mapped("name"))
        layers = moves.stock_valuation_layer_ids
        if not layers or float_compare(-sum(layers.mapped("quantity")), line.qty,
                                        precision_rounding=line.product_uom_id.rounding):
            return None, refs
        value = -sum(layers.mapped("value"))
        if value * line.qty <= 0:
            return None, refs
        return self.company_id.currency_id._convert(value, order.currency_id, self.company_id,
                                                    order.date_order.date()), refs

    def _recipe_estimate(self, product, center):
        if center == PENDING or "mrp.bom" not in self.env:
            return None, "Sin receta de planta identificada"
        warehouse = self.env["stock.warehouse"].search([
            ("company_id", "=", self.company_id.id), ("name", "=", center)])
        if len(warehouse) != 1:
            return None, "Almacén ambiguo o inactivo"
        recipes = self.env["mrp.bom"].search([
            ("company_id", "in", [False, self.company_id.id]), ("type", "=", "normal"),
            ("product_tmpl_id", "=", product.product_tmpl_id.id), ("product_id", "in", [False, product.id]),
            ("code", "=", center)])
        if len(recipes) != 1:
            return None, "Sin receta única para producto y planta"
        data = self.env["report.mrp.report_bom_structure"]._get_bom_data(
            recipes, warehouse, product=product, line_qty=recipes.product_qty, ignore_stock=True)
        def complete(node):
            return node["bom_cost"] > 0 and all(complete(c) for c in node.get("components", []))
        qty = recipes.product_uom_id._compute_quantity(recipes.product_qty, product.uom_id, round=False)
        if not qty or not complete(data):
            return None, "Receta con costos incompletos"
        return data["bom_cost"] / qty, recipes.display_name

    def _pos(self, sheet, other_partners, warehouses, activity):
        recipes = {}
        domain = [("order_id.company_id", "=", self.company_id.id),
                  ("order_id.state", "in", ["paid", "done", "invoiced"])]
        for line in self._rows("pos.order.line", domain + self._datetime_domain("order_id.date_order")):
            order = line.order_id
            center, evidence = self._pos_origin(line, warehouses)
            group = activity[(center, order.currency_id.name)]
            group["pos"] += line.price_subtotal
            stored = line.total_cost if line.is_total_cost_computed else None
            delivery, refs = self._delivery_cost(line)
            cost = delivery
            source = "Valoración de la entrega"
            if cost is None and stored is not None and stored * line.qty > 0:
                cost = order.currency_id.round(stored)
                source = "Costo registrado en POS"
            estimate = None
            recipe = ""
            if cost is None:
                group["missing"] += 1
                key = (line.product_id.id, center)
                if key not in recipes:
                    recipes[key] = self._recipe_estimate(line.product_id, center)
                unit, recipe = recipes[key]
                source = "Sin costo histórico comprobado"
                if unit is not None:
                    estimate = self.company_id.currency_id._convert(unit * line.qty, order.currency_id,
                        self.company_id, order.date_order.date())
                    group["estimate"] += estimate
                else:
                    group["unpriced"] += 1
            else:
                group["cost"] += cost
            group["lines"] += 1
            sheet.add(self._local(order.date_order), order.name, order.config_id.name,
                      center, line.product_id.display_name, line.qty, line.price_subtotal,
                      order.currency_id.name, order.account_move.name or "",
                      line.refunded_orderline_id.order_id.name or "",
                      "Sí" if order.partner_id.commercial_partner_id.id in other_partners else "", evidence,
                      stored, delivery, refs, source, cost, line.price_subtotal - cost if cost is not None else None,
                      recipe, estimate, line.price_subtotal - estimate if estimate is not None else None)

    def _allocations(self, aml, accounts, warehouses):
        parts = defaultdict(float)
        for key, percent in (aml.analytic_distribution or {}).items():
            matches = [accounts[item] for item in key.split(",") if item in accounts]
            if len(matches) == 1:
                parts[matches[0]] += percent
        allocated = sum(parts.values())
        if allocated > 100.00001 or any(pct < 0 for pct in parts.values()):
            return [(PENDING, 100, "Distribución por revisar")]
        result = [(center, pct, "Distribución analítica") for center, pct in parts.items()]
        if allocated < 99.99999:
            center, reason = self._inferred_center(aml, warehouses)
            result.append((center, 100 - allocated, reason))
        return result

    def _inferred_center(self, aml, warehouses):
        if aml.account_id.account_type not in ("income", "income_other", "expense_direct_cost"):
            return PENDING, "Sin centro de consumo documentado"
        invoice = aml.move_id
        if not invoice.is_sale_document(include_receipts=True):
            return PENDING, "Sin distribución del plan"
        original = invoice.reversed_entry_id
        orders = invoice.pos_order_ids or original.pos_order_ids
        pos_lines = orders.lines.filtered(lambda line: line.product_id == aml.product_id)
        names = {self._pos_origin(line, warehouses)[0] for line in pos_lines}
        if len(names) == 1 and PENDING not in names:
            return names.pop(), "Almacén registrado en POS (producto)"
        if not orders:
            sales = aml.sale_line_ids
            if sales:
                locations = sales.order_id.warehouse_id
                if len(locations) == 1:
                    return locations.name, "Almacén previsto del pedido de venta"
        return PENDING, "Sin almacén unívoco para el apunte"

    def _accounting(self, detail, summary, accounts, other_partners, warehouses):
        domain = [("company_id", "=", self.company_id.id), ("parent_state", "=", "posted"),
                  ("date", ">=", self.date_from), ("date", "<=", self.date_to),
                  ("account_id.account_type", "in", list(TYPES))]
        balances = defaultdict(lambda: defaultdict(float))
        currency = self.company_id.currency_id
        for aml in self._rows("account.move.line", domain):
            kind = TYPES[aml.account_id.account_type]
            sign = -1 if kind == "Ingresos" else 1
            total = sign * aml.balance
            parts = self._allocations(aml, accounts, warehouses)
            rest = total
            for index, (center, pct, reason) in enumerate(parts):
                amount = rest if index == len(parts) - 1 else currency.round(total * pct / 100)
                rest -= amount
                balances[center][kind] += amount
                detail.add(str(aml.date), aml.move_id.name, aml.id, aml.account_id.code,
                           aml.account_id.name, aml.product_id.display_name or "", kind, center,
                           reason, pct, amount, "Sí" if aml.partner_id.commercial_partner_id.id in other_partners else "")
        totals = [0.0, 0.0, 0.0]
        for center, values in sorted(balances.items()):
            amounts = [values[key] for key in ("Ingresos", "Costo de ventas", "Gastos")]
            incomplete = bool(amounts[0] and not amounts[1])
            summary.add(center, *amounts, None if incomplete else amounts[0] - amounts[1] - amounts[2],
                        "Ingresos sin costo contable neto" if incomplete else "Saldo según apuntes publicados")
            totals = [a + b for a, b in zip(totals, amounts)]
        incomplete = any(v["Ingresos"] and not v["Costo de ventas"] for v in balances.values())
        summary.add("TOTAL EMPRESA", *totals, None if incomplete else totals[0] - totals[1] - totals[2],
                    "Revisar centros sin costo" if incomplete else "Saldo según apuntes publicados")

    def action_export(self):
        self.ensure_one()
        if self.company_id not in self.env.companies:
            raise AccessError("Seleccione una empresa activa y autorizada.")
        if self.date_from > self.date_to:
            raise UserError("La fecha inicial debe ser anterior o igual a la fecha final.")
        self = self.with_company(self.company_id).with_context(
            tz=self.env.context.get("tz") or self.env.user.tz or "America/Guatemala")
        warehouses = defaultdict(list)
        for wh in self.env["stock.warehouse"].with_context(active_test=False).search([("company_id", "=", self.company_id.id)]):
            warehouses[wh.lot_stock_id.id].append(wh.name)
        accounts = {}
        if self.plan_id:
            selected = self.env["account.analytic.account"].with_context(active_test=False).search([
                ("plan_id", "child_of", self.plan_id.id), ("company_id", "in", [False, self.company_id.id])])
            by_name = defaultdict(list)
            for acc in selected:
                by_name[acc.name].append(acc.id)
            for name, ids in by_name.items():
                for record_id in ids:
                    accounts[str(record_id)] = name if len(ids) == 1 else f"{name} (ID {record_id})"
        other_partners = set((self.env.user.company_ids - self.company_id).partner_id.commercial_partner_id.ids)
        buffer = BytesIO()
        with xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as book:
            fmt = {"header": book.add_format({"bold": True, "font_color": "white", "bg_color": "#245669",
                                               "text_wrap": True, "valign": "vcenter"}),
                   "number": book.add_format({"num_format": "#,##0.00##;[Red](#,##0.00##);0.00"})}
            def sheet(name, headers, widths):
                return Sheet(book, name, headers.split("|"), widths, fmt)
            notes = sheet("Lectura", "Parámetro|Detalle", [26, 120])
            summary = sheet("Resultado", "Centro o almacén inferido|Ingresos|Costo de ventas|Gastos|Resultado contable|Control de cobertura", [37,21,21,21,21,40])
            detail = sheet("Apuntes", "Fecha contable|Asiento|ID apunte|Código|Cuenta|Producto|Rubro|Centro o almacén|Criterio|Porcentaje|Importe asignado|Intercompañía identificada", [15,26,13,18,34,32,18,30,46,16,22,20])
            orders = sheet("Compras", "Orden|Confirmación|Proveedor|Intercompañía identificada|Producto|Almacén previsto|Pedido|Unidad|Subtotal sin impuesto|Moneda|Recibido a hoy|Facturado a hoy", [25,20,38,20,36,30,15,14,22,11,16,16])
            operating = sheet("Actividad por almacén", "Almacén|Moneda|Recepciones netas a precio OC|Ventas POS sin impuestos|Costo histórico identificado|Líneas sin costo histórico|Margen bruto histórico completo|Costo estimado de líneas faltantes|Líneas sin histórico ni estimación|Margen bruto con estimaciones", [36,15,32,31,25,22,26,26,25,26])
            movements = sheet("Inventario", "Fecha efectiva|Operación|Transferencia|Orden de compra|Documento origen|Producto|Ubicación origen|Ubicación destino|Almacén origen actual|Almacén destino actual|Almacén previsto OC|Cantidad movida|Unidad base|Intercompañía identificada|Transferencia devuelta|Recepción neta a precio OC|Moneda OC", [20,26,27,23,30,36,54,54,28,28,28,17,15,18,26,25,15])
            pos = sheet("Ventas POS", "Fecha venta|Pedido POS|Caja|Almacén de despacho|Producto|Cantidad|Venta sin impuesto|Moneda|Factura|Ticket original|Intercompañía identificada|Criterio|Costo guardado POS|Costo de salida respaldado|Transferencia|Fuente del costo|Costo histórico utilizado|Margen bruto histórico|Receta o motivo|Costo estimado a receta vigente|Margen bruto estimado", [20,28,25,29,38,16,20,11,23,26,18,29,21,24,24,32,25,22,44,27,24])
            for label, value in [
                ("Empresa", self.company_id.name), ("Período", f"{self.date_from} a {self.date_to}"),
                ("Moneda contable", self.company_id.currency_id.name), ("Zona horaria", self.env.context["tz"]),
                ("Plan", self.plan_id.display_name or "Sin seleccionar"),
                ("Resultado", "Apuntes publicados de ingresos y gastos. La fila pendiente participa en el total."),
                ("Margen POS", "La valoración completa tiene prioridad sobre el costo guardado del ticket. Un costo cero requiere revisión."),
                ("Estimación", "Receta vigente de la planta de despacho, como supuesto de fabricación. No demuestra la planta ni el costo real de producción."),
                ("Centros", "El plan seleccionado tiene prioridad. La parte sin distribución puede inferirse del documento de venta. Consulte Criterio."),
                ("Compras", "Órdenes confirmadas en el período. Recibido y facturado son acumulados a la fecha de consulta."),
                ("Inventario", "Movimientos hechos por fecha efectiva. Cantidades positivas por movimiento; reste devoluciones al calcular recepción neta."),
                ("Almacén", "Ubicación de stock actual más cercana en la jerarquía. Un cambio histórico de configuración requiere revisión."),
                ("Ventas POS", "Detalle operativo. Ya puede estar reflejado en contabilidad; sumar ambas hojas duplicaría ingresos."),
                ("Intercompañía", "Marca socios de otras empresas accesibles al usuario. El resultado corresponde a la empresa seleccionada."),
            ]:
                notes.add(label, value)
            activity = defaultdict(lambda: defaultdict(float))
            self._purchase(orders, movements, warehouses, other_partners, activity)
            self._pos(pos, other_partners, warehouses, activity)
            self._accounting(detail, summary, accounts, other_partners, warehouses)
            for (wh, currency), values in sorted(activity.items()):
                covered = values["pos"] - values["cost"]
                operating.add(wh, currency, values["receipts"], values["pos"], values["cost"], values["missing"],
                              covered if values["lines"] and not values["missing"] else None,
                              values["estimate"], values["unpriced"],
                              covered - values["estimate"] if values["missing"] and not values["unpriced"] else None)
            for tab in (notes, summary, detail, orders, movements, pos, operating):
                tab.finish()
        self.write({"export_file": base64.b64encode(buffer.getvalue()),
                    "filename": f"Historico_centros_{self.company_id.id}_{self.date_from}_{self.date_to}.xlsx"})
        return {"type": "ir.actions.act_url", "target": "download",
                "url": f"/web/content/{self._name}/{self.id}/export_file/{self.filename}?download=true"}

