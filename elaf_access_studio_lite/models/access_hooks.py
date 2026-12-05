"""Server-side enforcement hooks (R1 to R7).

Every hook returns immediately for the superuser environment (``env.su``) and for users
without any profile (the engine's cached fast path).
"""
from odoo import api, models
from odoo.http import request


class IrModelAccess(models.Model):
    _inherit = 'ir.model.access'

    @api.model
    def check(self, model, mode='read', raise_exception=True):
        """R1 + R6: subtract the operations denied by the user's profiles.

        ``check`` is the single ACL gate of the ORM (create/read/write/unlink, search,
        has_access, menus, view access rights), so the denial applies to every path:
        web client, JSON-RPC, XML-RPC and imports.
        """
        result = super().check(model, mode, raise_exception=raise_exception)
        if not result or self.env.su:
            return result
        engine = self.env['elaf.access.engine']
        pid = engine._elaf_model_denial(model, mode)
        if pid:
            if raise_exception:
                raise engine._elaf_access_error(model, mode, pid)
            return False
        return result

    # Odoo 14: ``check`` is an ormcache'd method and ``call_cache_clearing_methods`` calls
    # ``self.check.clear_cache(self)``; keep that attribute on the override.
    check.clear_cache = lambda model, *args: model.pool._clear_cache()


class Base(models.AbstractModel):
    _inherit = 'base'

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


class MailThread(models.AbstractModel):
    _inherit = 'mail.thread'

    @api.model
    def _get_mail_message_access(self, res_ids, operation, model_name=None):
        """R6 'Allow chatter': read-only members post messages and plan activities on the
        records they can read (instead of needing the write right on the record).

        Odoo 14 asks this method which right on the document a message or activity
        operation requires; it may run on sudo recordsets, the user is still ``env.uid``.
        """
        result = super()._get_mail_message_access(res_ids, operation, model_name=model_name)
        if operation != 'create' or result != 'write':
            return result
        rs = self.env['elaf.access.engine'].sudo(False)._elaf_rs()
        if rs and rs['readonly'] and rs['allow_chatter']:
            return 'read'
        return result


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def _filter_access_rules_remaining(self, valid, operation, filter_access_rules_method):
        """R6 'Allow chatter' for activities: Odoo 14 checks the document's ``_mail_post_access``
        (write) for activities instead of ``_get_mail_message_access``; read-only members whose
        profile allows chatter need only the read right on the document."""
        result = super()._filter_access_rules_remaining(valid, operation, filter_access_rules_method)
        if operation == 'read' or self.env.su:
            return result
        remaining = self - result
        if not remaining:
            return result
        rs = self.env['elaf.access.engine']._elaf_rs()
        if not (rs and rs['readonly'] and rs['allow_chatter']):
            return result
        documents = {}
        for activity in remaining.sudo():
            documents.setdefault(activity.res_model, set()).add(activity.res_id)
        for doc_model, doc_ids in documents.items():
            if doc_model not in self.env:
                continue
            Document = self.env[doc_model]
            if getattr(Document, '_mail_post_access', 'write') != 'write':
                continue
            if not Document.check_access_rights('read', raise_exception=False):
                continue
            allowed = set(getattr(Document.browse(list(doc_ids)), filter_access_rules_method)('read').ids)
            result += remaining.filtered(lambda act: act.res_model == doc_model and act.res_id in allowed)
        return result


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
