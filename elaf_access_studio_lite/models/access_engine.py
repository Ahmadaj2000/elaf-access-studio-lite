"""Compiled restriction engine.

Every enforcement hook asks this engine whether the current user is restricted. The
restriction set of a user is compiled once from the user's profiles and cached with
``api.ormcache`` (registry 'default' cache) by user id and by the user's allowed
companies, so a lookup after the first one is a dictionary access without SQL.

Any change to a profile, its lines or its members calls ``_elaf_invalidate()``, which
clears the registry cache in this worker and signals the other workers at commit.
"""
import logging

from odoo import api, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

# Operations a profile can deny on a model.
OPERATIONS = ('read', 'create', 'write', 'unlink', 'export', 'import', 'archive', 'copy')
# Operations a read-only profile denies on business models.
READONLY_OPERATIONS = ('create', 'write', 'unlink', 'import', 'archive', 'copy')

# Technical models a read-only user may still create/modify: the web client, login,
# own preferences, notifications and presence need them. Transient models (wizards)
# are always allowed: whatever a wizard does on business models is checked there.
READONLY_ALLOWED_MODELS = frozenset({
    'res.users.settings', 'res.users.settings.volumes', 'res.users.log',
    'res.users.apikeys', 'res.users.apikeys.description', 'res.users.identitycheck',
    'res.device', 'res.device.log', 'bus.bus', 'bus.presence', 'mail.presence',
    'ir.attachment', 'ir.filters', 'ir.profile', 'auth_totp.device',
    'discuss.channel.member', 'web_tour.tour', 'spreadsheet.revision',
})
# Chatter models a read-only user may use only when the profile allows chatter.
READONLY_CHATTER_MODELS = frozenset({
    'mail.message', 'mail.followers', 'mail.activity', 'mail.notification',
    'mail.message.reaction', 'mail.tracking.value', 'mail.mail', 'mail.scheduled.message',
    'discuss.channel', 'mail.link.preview', 'mail.message.link.preview',
})


class ElafAccessEngine(models.AbstractModel):
    _name = 'elaf.access.engine'
    _description = 'Access Studio restriction engine'

    # ------------------------------------------------------------- caching
    @api.model
    def _elaf_invalidate(self):
        """Make every change effective immediately (this worker now, others at commit).

        Odoo 20 also keeps a per-transaction cache of read access: clear it too."""
        self.env.transaction.invalidate_ormcache('default')
        self.env.transaction.invalidate_access_cache()

    @api.model
    @api.ormcache('uid')
    def _elaf_user_companies(self, uid):
        user = self.env['res.users'].sudo().browse(uid)
        return frozenset(user.company_ids.ids), user.company_id.id

    @api.model
    def _elaf_company_key(self):
        """Allowed companies of the current request, validated against the user's companies."""
        user_cids, default_cid = self._elaf_user_companies(self.env.uid)
        ctx = self.env.context.get('allowed_company_ids')
        if ctx:
            key = tuple(sorted(cid for cid in ctx if cid in user_cids))
            if key:
                return key
        return (default_cid,)

    @api.model
    @api.ormcache('uid')
    def _elaf_user_profiles(self, uid):
        """Profiles that may apply to ``uid``: tuple of (profile id, frozenset of company ids)."""
        user = self.env['res.users'].sudo().browse(uid)
        if not user.exists():
            return ()
        group_ids = set(user._get_group_ids())
        profiles = self.env['elaf.access.profile'].sudo().with_context(active_test=True).search(
            [('group_id', 'in', list(group_ids))], order='sequence, id')
        if not profiles:
            return ()
        admin_group = self.env.ref('base.group_system', raise_if_not_found=False)
        is_admin = bool(admin_group and admin_group.id in group_ids)
        return tuple(
            (profile.id, frozenset(profile.company_ids.ids))
            for profile in profiles
            if not is_admin or profile._elaf_applies_to_admins()
        )

    @api.model
    @api.ormcache('uid', 'company_key')
    def _elaf_compiled(self, uid, company_key):
        """Merged restriction set of ``uid`` for the allowed companies ``company_key``.

        A profile applies when it has no company or shares a company with the allowed
        companies (deny wins). Returns None when nothing applies (fast path).
        """
        candidates = self._elaf_user_profiles(uid)
        keys = set(company_key)
        ids = [pid for pid, cids in candidates if not cids or cids & keys]
        if not ids:
            return None
        merged = self._elaf_empty_set()
        for profile in self.env['elaf.access.profile'].sudo().browse(ids):
            profile._elaf_merge_into(merged)
        if merged['allow_chatter'] is None:
            merged['allow_chatter'] = True
        return merged

    @api.model
    def _elaf_empty_set(self):
        """Shape of a compiled restriction set; Pro adds its own keys."""
        return {
            'profiles': {},          # profile id -> name
            'ops': {},               # model -> {operation: profile id}
            'all_ops': {},           # operation -> profile id (export/import on all models)
            'readonly': False,       # profile id of a read-only profile
            'allow_chatter': None,   # chatter allowed for read-only users (every profile must allow it)
            'nodebug': False,        # profile id disabling developer mode
            'menus': frozenset(),    # hidden menu ids (with their sub-menus)
        }

    @api.model
    def _elaf_rs(self):
        """Compiled restriction set of the current environment, or None if unrestricted."""
        if self.env.su:
            return None
        uid = self.env.uid
        if not self._elaf_user_profiles(uid):
            return None
        return self._elaf_compiled(uid, self._elaf_company_key())

    # ------------------------------------------------------------- queries
    @api.model
    def _elaf_readonly_allows(self, model, rs):
        if model in READONLY_ALLOWED_MODELS:
            return True
        if rs['allow_chatter'] and model in READONLY_CHATTER_MODELS:
            return True
        Model = self.env.registry.get(model)
        return bool(Model is not None and Model._transient)

    @api.model
    def _elaf_model_denial(self, model, operation, rs=None):
        """Profile id denying ``operation`` on ``model`` for the current user, or False."""
        rs = rs if rs is not None else self._elaf_rs()
        if not rs:
            return False
        model_ops = rs['ops'].get(model)
        pid = (model_ops and model_ops.get(operation)) or rs['all_ops'].get(operation)
        if pid:
            return pid
        if rs['readonly'] and operation in READONLY_OPERATIONS and not self._elaf_readonly_allows(model, rs):
            return rs['readonly']
        return False

    @api.model
    def _elaf_denied_by_readonly_only(self, model, operation, rs=None):
        """True when ``operation`` on ``model`` is denied only by a read-only profile (no model line
        and no profile-wide flag denies it)."""
        rs = rs if rs is not None else self._elaf_rs()
        if not rs or not rs['readonly']:
            return False
        model_ops = rs['ops'].get(model)
        return not ((model_ops and model_ops.get(operation)) or rs['all_ops'].get(operation))

    @api.model
    def _elaf_check_op(self, model, operation):
        """Raise a clear AccessError when ``operation`` on ``model`` is denied."""
        pid = self._elaf_model_denial(model, operation)
        if pid:
            raise self._elaf_access_error(model, operation, pid)

    @api.model
    def _elaf_hidden_menu_ids(self):
        rs = self._elaf_rs()
        return rs['menus'] if rs else frozenset()

    @api.model
    def _elaf_debug_disabled(self):
        rs = self._elaf_rs()
        return bool(rs and rs['nodebug'])

    # ------------------------------------------------------------- messages
    @api.model
    def _elaf_operation_label(self, operation):
        _ = self.env._
        return {
            'read': _("reading"),
            'create': _("creating"),
            'write': _("modifying"),
            'unlink': _("deleting"),
            'export': _("exporting"),
            'import': _("importing"),
            'archive': _("archiving or unarchiving"),
            'copy': _("duplicating"),
            'call': _("running this action on"),
            'chatter': _("posting messages or scheduling activities on"),
            'field_read': _("reading this field of"),
            'field_write': _("modifying this field of"),
        }.get(operation, operation)

    @api.model
    def _elaf_model_label(self, model):
        name = self.env['ir.model'].sudo()._get(model).name if model in self.env else ''
        return name or model

    @api.model
    def _elaf_profile_name(self, pid):
        rs = self._elaf_rs()
        if rs and pid in rs['profiles']:
            return rs['profiles'][pid]
        return self.env['elaf.access.profile'].sudo().browse(pid).name or ''

    @api.model
    def _elaf_denial_message(self, model, operation, pid, detail=None):
        message = self.env._(
            "Access Studio: your profile «%(profile)s» does not allow %(operation)s %(document)s. "
            "Ask an administrator.",
            profile=self._elaf_profile_name(pid),
            operation=self._elaf_operation_label(operation),
            document=self._elaf_model_label(model),
        )
        if detail:
            message = "%s\n(%s)" % (message, detail)
        return message

    @api.model
    def _elaf_access_error(self, model, operation, pid, detail=None):
        _logger.info("Access Studio denied %s on %s for uid %s (profile %s)", operation, model, self.env.uid, pid)
        self._elaf_on_denial(model, operation, pid, detail)
        return AccessError(self._elaf_denial_message(model, operation, pid, detail))

    @api.model
    def _elaf_on_denial(self, model, operation, pid, detail=None):
        """Hook called for every denial that raises (Pro logs it)."""
