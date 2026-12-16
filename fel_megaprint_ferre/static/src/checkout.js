/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

import { ReceiptScreen } from "@point_of_sale/app/screens/receipt_screen/receipt_screen";
import { onMounted } from "@odoo/owl";

const running = new Set();
const waiting = new Map();
const activeDownloads = new Set();

// Timings stay in the browser. No customer, amount, ticket or UUID in the trace.
function timing(job, phase) {
    if (!job.test) return;
    job.times[phase] = Math.round(performance.now() - job.start);
    console.debug("[FEL QA ms]", phase, job.times[phase]);
}

function release(job) {
    if (job.released) return;
    job.released = true;
    clearTimeout(job.timer);
    if (waiting.get(job.uuid) === job) waiting.delete(job.uuid);
    if (!job.id || activeDownloads.has(job.id)) return;
    activeDownloads.add(job.id);
    timing(job, "pdf_start");
    Promise.resolve().then(() => job.service.downloadPdf(job.id)).then(() => {
        timing(job, "pdf_done");
    }).catch(() => {
        timing(job, "pdf_error");
        job.notification.add("Descargue el PDF desde Facturación. No vuelva a cobrar ni a validar.", {
            title: "Venta registrada · PDF pendiente · " + job.ref,
            type: "warning", sticky: true,
        });
    }).finally(() => activeDownloads.delete(job.id));
}

patch(ReceiptScreen.prototype, {
    setup() {
        super.setup(...arguments);
        onMounted(() => {
            const job = waiting.get(this.currentOrder?.uuid);
            if (!job) return;
            timing(job, "receipt_mounted");
            // Give the browser a paint opportunity before requesting the PDF.
            window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
                timing(job, "receipt_frame");
                release(job);
            }));
        });
    },
});

const pending = (order) => Boolean(order?.config?.jb_fel_enabled &&
    order.is_to_invoice() && !order.raw.account_move);
const label = (order) => order.pos_reference || order.name || order.uuid;

patch(PosOrder.prototype, {
    export_for_printing() {
        const data = super.export_for_printing(...arguments);
        data.jbPending = pending(this);
        data.jbTest = Boolean(this.config?.jb_fel_test);
        return data;
    },
});

patch(PaymentScreen.prototype, {
    async validateOrder() {
        const start = performance.now();
        this.jbValidationStart = start;
        try {
            return await super.validateOrder(...arguments);
        } finally {
            if (this.jbValidationStart === start) this.jbValidationStart = undefined;
        }
    },

    async _finalizeValidation() {
        const order = this.currentOrder;
        if (!this.pos.config.jb_fel_enabled || !order.is_to_invoice()) {
            return super._finalizeValidation(...arguments);
        }
        if (running.has(order.uuid)) return;
        if (!order.uuid || order.raw.account_move || order.state !== "draft") {
            this.notification.add("Revise el ticket original. No repita el cobro.", {
                title: "Pedido ya procesado o en curso", type: "warning", sticky: true,
            });
            return;
        }
        const ref = label(order);
        const job = {
            ref, uuid: order.uuid, start: this.jbValidationStart ?? performance.now(), times: {},
            test: this.pos.config.jb_fel_test, service: this.env.services.account_move,
            notification: this.env.services.notification,
        };
        timing(job, "validation_ready");
        this.jbJob = job;
        running.add(order.uuid);
        const warn = (event) => { event.preventDefault(); event.returnValue = true; };
        window.addEventListener("beforeunload", warn);
        let close;
        let slow;
        try {
            close = this.notification.add("Conserve esta pantalla y no repita el cobro.", {
                title: "Procesando ticket " + ref, type: "info", sticky: true,
            });
            slow = setTimeout(() => {
                close?.();
                close = this.notification.add("La respuesta tarda. No cree otra venta. Consulte Seguimiento MegaPrint con este ticket.", {
                    title: "Esperando confirmación · " + ref, type: "warning", sticky: true,
                });
            }, 4000);
            return await super._finalizeValidation(...arguments);
        } finally {
            clearTimeout(slow);
            window.removeEventListener("beforeunload", warn);
            running.delete(order.uuid);
            close?.();
            this.jbJob = null;
            if (job.id && !job.released) {
                // Auto-print, skipped receipt, hidden tab or render failure.
                // Even without a mounted receipt, the confirmed PDF still runs.
                job.timer = setTimeout(() => release(job), 2500);
            }
        }
    },

    shouldDownloadInvoice() {
        const wanted = super.shouldDownloadInvoice(...arguments);
        const order = this.currentOrder;
        const job = this.jbJob;
        if (job && job.uuid === order.uuid && order.raw.account_move) {
            timing(job, "sync_done");
            if (wanted && this.pos.config.jb_fel_fast && running.has(order.uuid)) {
                job.id = order.raw.account_move;
                waiting.set(job.uuid, job);
                return false;
            }
        }
        return wanted;
    },

    async afterOrderValidation() {
        const order = this.currentOrder;
        if (pending(order)) {
            // Core also calls this hook on ConnectionLostError. Never auto-print a success.
            this.pos.showScreen("ReceiptScreen");
            this.env.services.dialog.add(AlertDialog, {
                title: "Factura sin confirmar · " + label(order),
                body: "Conserve el ticket. Al recuperar la conexión revise la orden y Seguimiento MegaPrint. No repita el cobro ni cree otra venta.",
            });
            return;
        }
        return super.afterOrderValidation(...arguments);
    },
});
