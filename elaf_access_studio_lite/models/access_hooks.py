"""Server-side enforcement hooks (R1 to R7), Odoo 20.

Every hook returns immediately for the superuser environment (``env.su``) and for users
without any profile (the engine's cached fast path).
"""
from odoo import api, models
from odoo.fields import Domain
from odoo.http import request


class IrAccess(models.Model):
    _inherit = 'ir.access'

    def _make_model_access_error(self, model_name, operation):
        """Name the Access Studio profile when it is the reason why the model is refused."""
        engine = self.env['elaf.access.engine']
        pid = not self.env.su and engine._elaf_model_denial(model_name, operation)
        if pid:
            return engine._elaf_access_error(model_name, operation, pid)
        return super()._make_model_access_error(model_name, operation)


class Base(models.AbstractModel):
    _inherit = 'base'

    @api.model
    def _access_domain(self, operation):
        """R1 + R6: subtract the operations denied by the user's profiles.

        Odoo 20 merged ir.model.access and ir.rule into ir.access; ``_access_domain`` is the
        single access gate of the ORM (check_access, has_access, search, fetch, menus, views),
        so returning an empty domain refuses the operation on every path: web client,
        JSON-RPC, XML-RPC, /json/2 and imports. ``has_access`` does not raise, so it does not
        log a denial; the error (and the denial log) comes from ``_make_model_access_error``.
        """
        domain = super()._access_domain(operation)
        if self.env.su or domain.is_false():
            return domain
        engine = self.env['elaf.access.engine']
        if engine._elaf_model_denial(self._name, operation):
            if (operation == 'write' and self._name in ('res.users', 'res.partner')
                    and engine._elaf_denied_by_readonly_only(self._name, operation)):
                # Read-only members keep their own preferences and password (Odoo 20 checks own
                # user writes with ir.access, including the parent res.partner, where Odoo 19
                # used sudo): only their own user and partner records stay writable.
                own = self.env.uid if self._name == 'res.users' else self.env.user.sudo().partner_id.id
                return domain & Domain('id', '=', own)
            return Domain.FALSE
        return domain

    def _make_access_error_message(self, operation, domain):
        """Name the Access Studio profile in the error (also when a read-only member is limited to
        their own user / partner record and tries another record)."""
        engine = self.env['elaf.access.engine']
        pid = not self.env.su and engine._elaf_model_denial(self._name, operation)
        if pid:
            return engine._elaf_access_error(self._name, operation, pid)
        return super()._make_access_error_message(operation, domain)

    def export_data(self, fields_to_export):
        """R2: deny export (used by /web/export/csv and /web/export/xlsx)."""
        if not self.env.su:
            self.env['elaf.access.engine']._elaf_check_op(self._name, 'export')
        return super().export_data(fields_to_export)

    @api.model
    def load(self, fields, data):
        """R3: deny import (base_import ends in ``load``)."""
        if not self.env.su:
            self.env['elaf.access.engine']._elaf_check_op(self._name, 'import')
        return super().load(fields, data)

    def copy(self, default=None):
        """R4: deny duplicate."""
        if not self.env.su:
            self.env['elaf.access.engine']._elaf_check_op(self._name, 'copy')
        return super().copy(default=default)

    def write(self, vals):
        """R4: deny archive / unarchive (action_archive, action_unarchive, toggle_active
        and direct writes of the active field all end here)."""
        if not self.env.su and self._active_name and self._active_name in vals:
            self.env['elaf.access.engine']._elaf_check_op(self._name, 'archive')
        return super().write(vals)

    def _mail_get_operation_for_mail_message_operation(self, message_operation):
        """R6 'Allow chatter': read-only members post messages and plan activities on the
        records they can read (instead of needing the write right on the record).

        The mail module evaluates this on sudo recordsets; the user is still ``env.uid``.
        Odoo 20 returns a list of (document domain, operation) pairs.
        """
        result = super()._mail_get_operation_for_mail_message_operation(message_operation)
        if message_operation != 'create' or not result:
            return result
        rs = self.env['elaf.access.engine'].sudo(False)._elaf_rs()
        if not (rs and rs['readonly'] and rs['allow_chatter']):
            return result
        return [(domain, 'read' if operation == 'write' else operation) for domain, operation in result]


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _visible_menu_ids(self, debug=False):
        """R5: hidden menus (and their sub-menus) are never sent to the client."""
        visible = super()._visible_menu_ids(debug)
        if self.env.su:
            return visible
        hidden = self.env['elaf.access.engine']._elaf_hidden_menu_ids()
        if not hidden or not (hidden & visible):
            return visible
        remaining = visible - hidden
        # Keep folder menus only when one of their descendants still has an action.
        menus = self.sudo().browse(remaining)
        kept = set()
        for menu in menus:
            if not menu.action:
                continue
            node = menu
            while node and node.id in remaining and node.id not in kept:
                kept.add(node.id)
                node = node.parent_id
        return frozenset(kept)


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _handle_debug(cls):
        """R7: developer mode stays off for members of a 'no developer mode' profile."""
        super()._handle_debug()
        if not request or not request.session.debug or not request.session.uid:
            return
        env = request.env
        if env.uid != request.session.uid:
            env = env(user=request.session.uid)
        if 'elaf.access.engine' in env and env['elaf.access.engine']._elaf_debug_disabled():
            request.session.debug = ''
