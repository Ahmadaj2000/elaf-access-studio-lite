odoo.define('elaf_access_studio_lite.dashboard', function (require) {
"use strict";

// Odoo 14: legacy client action (OwlClientAction) mounting an OWL 1 component.
const core = require('web.core');
const OwlClientAction = require('elaf_access_studio_lite.OwlClientAction');
const { Component } = owl;
const { onWillStart, useState } = owl.hooks;

class ElafAccessDashboard extends Component {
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
            this.state.data = await this.orm.call("elaf.access.profile", "get_dashboard_data", [{}]);
            if (this.state.data.milestone === "first") {
                this.props.bridge.notify(
                    this.env._t("Your first access profile is enforcing its restrictions on the server."),
                    this.env._t("Access Studio"),
                    "success"
                );
            }
        } catch (e) {
            this.state.error = (e && e.data && e.data.message) || (e && e.message) || String(e);
        } finally {
            this.state.loading = false;
        }
    }

    get usage() {
        return this.state.data && this.state.data.usage;
    }

    barStyle(pct) {
        return `width: ${pct || 0}%`;
    }

    toneOf(pct) {
        return pct >= 100 ? "bad" : pct >= 80 ? "warn" : "";
    }

    openKpi(kpi) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: kpi.label,
            res_model: kpi.action.res_model,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: kpi.action.domain,
            target: "current",
        });
    }

    onKpiKey(ev, kpi) {
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.openKpi(kpi);
        }
    }

    openRecord(model, id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openUncovered() {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: this.env._t("Users Without Profile"),
            res_model: "res.users",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: this.state.data.uncovered_domain,
        });
    }

    openProfiles() {
        this.action.doAction("elaf_access_studio_lite.elaf_access_profile_action");
    }

    newProfile() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "elaf.access.profile",
            views: [[false, "form"]],
            target: "current",
        });
    }

    openComparison() {
        this.action.doAction("elaf_access_studio_lite.elaf_access_comparison_action");
    }

    openAction(xmlid) {
        this.action.doAction(xmlid);
    }
}

ElafAccessDashboard.template = "elaf_access_studio_lite.Dashboard";

const Action = OwlClientAction.extend({ Component: ElafAccessDashboard });
core.action_registry.add("elaf_access_studio_lite.dashboard", Action);

return Action;
});
