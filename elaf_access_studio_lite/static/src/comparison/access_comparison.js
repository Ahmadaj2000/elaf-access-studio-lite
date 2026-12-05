odoo.define('elaf_access_studio_lite.comparison', function (require) {
"use strict";

// Odoo 14: legacy client action (OwlClientAction) mounting an OWL 1 component.
const core = require('web.core');
const OwlClientAction = require('elaf_access_studio_lite.OwlClientAction');
const { Component } = owl;
const { onWillStart, useState } = owl.hooks;

class ElafAccessComparison extends Component {
    setup() {
        // Bridge to the legacy services (see OwlClientAction).
        this.orm = this.props.bridge;
        this.action = this.props.bridge;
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

const Action = OwlClientAction.extend({ Component: ElafAccessComparison });
core.action_registry.add("elaf_access_studio_lite.comparison", Action);

return Action;
});
