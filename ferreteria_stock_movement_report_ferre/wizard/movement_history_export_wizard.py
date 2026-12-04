import base64
import io
from collections import defaultdict

import xlsxwriter

from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError


class FerreteriaMovementHistoryExportWizard(models.TransientModel):
    _name = "ferreteria.movement.history.export.wizard"
    _description = "Exportar historial de movimientos"

    date_from = fields.Date(string="Desde")
    date_to = fields.Date(string="Hasta")
    warehouse_ids = fields.Many2many("stock.warehouse", string="Almacenes")
    product_ids = fields.Many2many("product.product", string="Productos")
    file_data = fields.Binary(readonly=True)
    file_name = fields.Char(readonly=True)

    def _allowed_warehouses(self):
        user = self.env.user
        warehouses = self.env["stock.warehouse"].search([
            ("active", "=", True),
            ("company_id", "in", self.env.companies.ids),
        ])
        if user.ferreteria_scope_enforced:
            warehouses &= user.ferreteria_allowed_warehouse_ids
        return warehouses

    def _selected_warehouses(self):
        allowed = self._allowed_warehouses()
        selected = self.warehouse_ids or allowed
        if selected - allowed:
            raise AccessError(_("No puede consultar almacenes fuera de su ámbito autorizado."))
        if not selected:
            raise UserError(_("No hay almacenes autorizados para este reporte."))
        return selected

    def _line_warehouse(self, line, warehouses):
        picking_warehouse = line.move_id.picking_type_id.warehouse_id
        if picking_warehouse:
            return picking_warehouse if picking_warehouse in warehouses else False
        source_path = {int(value) for value in (line.location_id.parent_path or "").split("/") if value}
        destination_path = {int(value) for value in (line.location_dest_id.parent_path or "").split("/") if value}
        for warehouse in warehouses:
            if (
                warehouse.view_location_id.id in source_path
                or warehouse.view_location_id.id in destination_path
            ):
                return warehouse
        return False

    def _end_exclusive(self):
        return fields.Datetime.add(fields.Datetime.start_of(self.date_to, "day"), days=1)

    def _get_lines(self):
        self.ensure_one()
        warehouses = self._selected_warehouses()
        domain = [("state", "=", "done")]
        if self.date_from:
            domain.append(("date", ">=", fields.Datetime.to_string(fields.Datetime.start_of(self.date_from, "day"))))
        if self.date_to:
            domain.append(("date", "<", fields.Datetime.to_string(self._end_exclusive())))
        if self.product_ids:
            domain.append(("product_id", "in", self.product_ids.ids))
        location_ids = self.env["stock.location"].search([
            "|",
            ("id", "child_of", warehouses.mapped("view_location_id").ids),
            ("usage", "in", ["supplier", "customer", "inventory", "transit"]),
        ]).ids
        domain += ["|", ("location_id", "in", location_ids), ("location_dest_id", "in", location_ids)]
        lines = self.env["stock.move.line"].search(domain, order="date, id")
        return lines.filtered(lambda line: bool(self._line_warehouse(line, warehouses)))

    def _request_destinations(self, dispatches):
        """Use confirmed JB request lines visible to a dispatcher with limited warehouse access."""
        model = "ferreteria.transfer.request.line"
        if model not in self.env or not self.env[model].has_access("read"):
            return {}
        request_lines = self.env[model]
        needed = {"dispatch_move_id", "company_id", "state", "received_qty", "request_id", "product_id"}
        if not needed.issubset(request_lines._fields):
            return {}
        requests = self.env[request_lines._fields["request_id"].comodel_name]
        if not {"requesting_warehouse_id", "receipt_date"}.issubset(requests._fields) or not requests.has_access("read"):
            return {}
        domain = [
            ("dispatch_move_id", "in", dispatches.move_id.ids),
            ("company_id", "in", self.env.companies.ids),
            ("state", "in", ["received", "incident", "closed"]),
            ("received_qty", ">", 0),
            ("request_id.receipt_date", "!=", False),
            ("product_id.tracking", "=", "none"),
        ]
        if self.date_to:
            domain.append(("request_id.receipt_date", "<", self._end_exclusive()))
        return {
            item.dispatch_move_id.id: item.request_id.requesting_warehouse_id
            for item in request_lines.search(domain)
        }

    def _dispatch_destinations(self, dispatches):
        """Match completed receipts to dispatch lines, including their product and lot."""
        domain = [
            ("move_id.move_orig_ids", "in", dispatches.move_id.ids),
            ("company_id", "in", self.env.companies.ids),
            ("state", "=", "done"),
            ("quantity", ">", 0),
            ("location_id.usage", "=", "transit"),
            ("location_dest_id.usage", "=", "internal"),
        ]
        if self.date_to:
            domain.append(("date", "<", self._end_exclusive()))
        arrivals = defaultdict(set)
        for receipt in self.env["stock.move.line"].search(domain):
            branch = receipt.location_dest_id.warehouse_id
            origins = receipt.move_id.move_orig_ids
            if len(origins) != 1 or not branch or branch.company_id != receipt.company_id:
                continue
            key = (origins.id, receipt.company_id.id, receipt.product_id.id,
                   receipt.location_id.id, receipt.lot_id.id)
            arrivals[key].add((branch.id, branch.name))

        requests = self._request_destinations(dispatches)
        result = {}
        for line in dispatches:
            key = (line.move_id.id, line.company_id.id, line.product_id.id,
                   line.location_dest_id.id, line.lot_id.id)
            origin = line.location_id.warehouse_id
            names = {name for branch_id, name in arrivals[key] if branch_id != origin.id}
            branch = requests.get(line.move_id.id)
            if branch and branch.company_id == line.company_id and branch != origin:
                names.add(branch.name)
            if names:
                result[line.id] = ", ".join(sorted(names))
            elif line.move_id.picking_type_id.code == "internal" and not arrivals[key]:
                result[line.id] = _("Sin recepción verificable")
        return result

    def _destination_branches(self, lines):
        result = {}
        dispatches = lines.filtered(
            lambda line: line.location_id.usage == "internal"
            and line.location_id.warehouse_id
            and line.location_dest_id.usage == "transit"
        )
        if dispatches:
            result.update(self._dispatch_destinations(dispatches))
        inbound = lines.filtered(lambda line: line.location_id.usage == "transit"
                                and line.location_dest_id.usage == "internal")
        origins_by_receipt = defaultdict(set)
        if inbound:
            inbound_ids = set(inbound.move_id.ids)
            origins = self.env["stock.move"].search([
                ("move_dest_ids", "in", list(inbound_ids)),
                ("state", "=", "done"),
                ("location_dest_id.usage", "=", "transit"),
                ("company_id", "in", self.env.companies.ids),
            ])
            for move in origins:
                origin = move.location_id.warehouse_id if move.location_id.usage == "internal" else False
                for receipt_id in inbound_ids.intersection(move.move_dest_ids.ids):
                    key = (receipt_id, move.company_id.id, move.product_id.id, move.location_dest_id.id)
                    origins_by_receipt[key].add(origin.id if origin else False)
        for line in lines:
            destination = line.location_dest_id
            branch = destination.warehouse_id
            if destination.usage != "internal" or not branch or branch.company_id != line.company_id:
                continue
            source = line.location_id
            if source.usage == "internal":
                origin = source.warehouse_id
                if origin and origin.company_id == line.company_id and origin != branch:
                    result[line.id] = branch.name
            elif source.usage == "transit":
                # JB uses an internal receipt. Standard resupply can use an incoming picking.
                key = (line.move_id.id, line.company_id.id, line.product_id.id, source.id)
                origins = origins_by_receipt.get(key)
                if origins:
                    if origins - {False, branch.id}:
                        result[line.id] = branch.name
                elif line.move_id.picking_type_id.code == "internal":
                    result[line.id] = branch.name
        return result

    def _build_xlsx(self, lines):
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet("Historial")
        header = workbook.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E78", "border": 1})
        date_fmt = workbook.add_format({"num_format": "yyyy-mm-dd hh:mm", "border": 1})
        number_fmt = workbook.add_format({"num_format": "#,##0.0000", "border": 1})
        text_fmt = workbook.add_format({"border": 1})
        columns = ["Fecha", "Referencia", "Producto", "Desde", "A", "Cantidad", "Estado", "Usuario", "Proveedor", "Sucursal destino"]
        branches = self._destination_branches(lines)
        for col, label in enumerate(columns):
            sheet.write(0, col, label, header)
        state_field = self.env["stock.move.line"]._fields["state"]
        state_labels = dict(state_field._description_selection(self.env))
        for row, line in enumerate(lines, start=1):
            values = [
                fields.Datetime.context_timestamp(self, line.date).replace(tzinfo=None) if line.date else None,
                line.reference or line.move_id.reference or line.move_id.origin or "",
                line.product_id.display_name or "",
                line.location_id.complete_name or line.location_id.display_name or "",
                line.location_dest_id.complete_name or line.location_dest_id.display_name or "",
                line.product_uom_id._compute_quantity(line.quantity, line.product_id.uom_id),
                state_labels.get(line.state, line.state or ""),
                line.ferreteria_report_user_id.name or "",
                line.ferreteria_supplier_id.display_name or "",
            ]
            sheet.write_datetime(row, 0, values[0], date_fmt) if values[0] else sheet.write_blank(row, 0, None, date_fmt)
            for col in range(1, 5):
                sheet.write(row, col, values[col], text_fmt)
            sheet.write_number(row, 5, values[5], number_fmt)
            for col in range(6, 9):
                sheet.write(row, col, values[col], text_fmt)
            if line.id in branches:
                sheet.write_string(row, 9, branches[line.id], text_fmt)
            else:
                sheet.write_blank(row, 9, None, text_fmt)
        sheet.freeze_panes(1, 0)
        sheet.autofilter(0, 0, max(len(lines), 1), len(columns) - 1)
        sheet.set_column(0, 0, 18)
        sheet.set_column(1, 1, 22)
        sheet.set_column(2, 4, 34)
        sheet.set_column(5, 5, 14)
        sheet.set_column(6, 8, 22)
        sheet.set_column(9, 9, 32)
        workbook.close()
        return output.getvalue()

    def action_export_xlsx(self):
        self.ensure_one()
        content = self._build_xlsx(self._get_lines())
        self.write({
            "file_data": base64.b64encode(content),
            "file_name": "historial_movimientos_inventario.xlsx",
        })
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/file_data/{self.file_name}?download=true",
            "target": "self",
        }
