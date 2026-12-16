/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { onMounted } from "@odoo/owl";

// No interval, no token and no blocking the cashier. A background failure
// only means the next sale will negotiate its own HTTPS connection.
const last = new Map();
const pending = new Set();
function prepare(pos) {
    const id = pos?.config?.id;
    if (!id || !pos.config.jb_fel_fast || pending.has(id) || navigator.onLine === false) return;
    const now = performance.now();
    if (now - (last.get(id) ?? -Infinity) < 45000) return;
    last.set(id, now);
    pending.add(id);
    Promise.resolve().then(() =>
        pos.env.services.orm.silent.call("pos.config", "jb_prepare_transport", [[id]])
    ).catch(() => {}).finally(() => pending.delete(id));
}

for (const Screen of [ProductScreen, PaymentScreen]) {
    patch(Screen.prototype, {
        setup() {
            super.setup(...arguments);
            onMounted(() => prepare(this.pos));
        },
    });
}
patch(PosStore.prototype, {
    async addLineToOrder(...args) {
        prepare(this);
        return super.addLineToOrder(...args);
    },
});
