/** @odoo-module */
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

// Odoo 15: OWL 1 (hooks under owl.hooks).
const { Component } = owl;
const { onWillStart, useState } = owl.hooks;

export class ElafAccessComparison extends Component {
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ loading: true, error: null, data: null });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            this.state.data = await this.orm.call("elaf.access.profile", "get_edition_comparison", []);
        } catch (e) {
            this.state.error = (e && e.data && e.data.message) || (e && e.message) || String(e);
        } finally {
            this.state.loading = false;
        }
    }

    isBool(value) {
        return value === true || value === false;
    }

    openDashboard() {
        this.action.doAction("elaf_access_studio_lite.elaf_access_dashboard_action");
    }
}

ElafAccessComparison.template = "elaf_access_studio_lite.Comparison";

registry.category("actions").add("elaf_access_studio_lite.comparison", ElafAccessComparison);
