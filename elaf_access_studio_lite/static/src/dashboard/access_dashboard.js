import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class ElafAccessDashboard extends Component {
    static template = "elaf_access_studio_lite.Dashboard";
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = proxy({ loading: true, error: null, data: null });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            this.state.data = await this.orm.call("elaf.access.profile", "get_dashboard_data", [{}]);
            if (this.state.data.milestone === "first") {
                this.notification.add(
                    _t("Your first access profile is enforcing its restrictions on the server."),
                    { type: "success", title: _t("Access Studio") }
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
            name: _t("Users Without Profile"),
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

registry.category("actions").add("elaf_access_studio_lite.dashboard", ElafAccessDashboard);
