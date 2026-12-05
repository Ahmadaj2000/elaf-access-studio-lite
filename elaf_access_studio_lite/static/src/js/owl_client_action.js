odoo.define('elaf_access_studio_lite.OwlClientAction', function (require) {
"use strict";

/**
 * Odoo 14 runs the legacy web client: client actions are AbstractAction widgets registered
 * in core.action_registry. Access Studio's dashboards are OWL 1 components; this widget
 * mounts one with ComponentWrapper and hands it a small bridge to the legacy services
 * (RPC with the user context, do_action, notifications).
 */
const AbstractAction = require('web.AbstractAction');
const { ComponentWrapper } = require('web.OwlCompatibility');

const OwlClientAction = AbstractAction.extend({
    /** OWL component class, set by the subclasses. */
    Component: null,

    /**
     * @override
     */
    start: async function () {
        await this._super(...arguments);
        const self = this;
        const bridge = {
            call(model, method, args, kwargs) {
                return self._rpc({ model, method, args: args || [], kwargs: kwargs || {} });
            },
            doAction(action, options) {
                return self.do_action(action, options);
            },
            notify(message, title, type) {
                self.displayNotification({ message, title, type: type || 'info' });
            },
        };
        this.component = new ComponentWrapper(this, this.Component, { bridge });
        return this.component.mount(this.el);
    },
    /**
     * @override
     */
    on_attach_callback: function () {
        this._super(...arguments);
        if (this.component) {
            this.component.on_attach_callback();
        }
    },
    /**
     * @override
     */
    on_detach_callback: function () {
        if (this.component) {
            this.component.on_detach_callback();
        }
        this._super(...arguments);
    },
    /**
     * @override
     */
    destroy: function () {
        if (this.component) {
            this.component.destroy();
            this.component = undefined;
        }
        this._super(...arguments);
    },
});

return OwlClientAction;
});
