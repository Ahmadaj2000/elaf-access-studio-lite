from markupsafe import Markup, escape

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.addons.base.models.res_users import is_reified_group

# Models whose restriction would break login, the web client or this module itself.
PROTECTED_MODELS = frozenset({
    'res.users', 'res.groups', 'res.company', 'res.lang', 'res.users.settings',
    'res.currency', 'res.country', 'base', 'mail.presence', 'res.device', 'res.device.log',
})
PROTECTED_PREFIXES = ('ir.', 'bus.', 'elaf.access.', 'res.users.', 'res.groups.')

# (operation, field name) of the per-model deny flags.
MODEL_OPERATION_FIELDS = (
    ('read', 'deny_read'),
    ('create', 'deny_create'),
    ('write', 'deny_write'),
    ('unlink', 'deny_unlink'),
    ('export', 'deny_export'),
    ('import', 'deny_import'),
    ('archive', 'deny_archive'),
    ('copy', 'deny_copy'),
)


def _is_protected_model(model):
    return model in PROTECTED_MODELS or model.startswith(PROTECTED_PREFIXES)


class ElafAccessProfile(models.Model):
    _name = 'elaf.access.profile'
    _description = 'Access Profile'
    _inherit = ['mail.thread']
    _order = 'sequence, name, id'

    name = fields.Char(required=True, tracking=True, translate=False)
    active = fields.Boolean(default=True, tracking=True)
    sequence = fields.Integer(default=10)
    description = fields.Text(help="What this profile is for and who should be in it.")
    company_ids = fields.Many2many(
        'res.company', 'elaf_access_profile_company_rel', 'profile_id', 'company_id',
        string='Companies', default=lambda self: self.env.company,
        help="The profile applies when the user works in one of these companies. "
             "Lite edition: exactly one company.")
    group_id = fields.Many2one(
        'res.groups', string='Technical Group', readonly=True, copy=False, ondelete='restrict', index=True,
        help="Technical group owned by this profile. Assigning a user to the profile adds the user to it.")
    user_ids = fields.Many2many(
        'res.users', string='Users', compute='_compute_user_ids', inverse='_inverse_user_ids',
        search='_search_user_ids', domain=[('share', '=', False)],
        help="Internal users restricted by this profile.")
    user_count = fields.Integer(compute='_compute_user_ids', string='Users Count')

    # R6, R7 and profile-wide R2/R3 flags
    readonly_user = fields.Boolean(
        'Read-only Users', tracking=True,
        help="Members cannot create, modify or delete business records. Login, own preferences, "
             "password changes and notifications keep working.")
    allow_chatter = fields.Boolean(
        'Allow Chatter', tracking=True,
        help="Read-only members may still post messages, follow records and handle activities.")
    disable_debug = fields.Boolean(
        'Disable Developer Mode', tracking=True,
        help="Developer mode is switched off for members, even with ?debug=1 in the URL.")
    deny_export_all = fields.Boolean('Deny Export (all models)', tracking=True)
    deny_import_all = fields.Boolean('Deny Import (all models)', tracking=True)

    # R1-R4 per model, R5 menus
    model_restriction_ids = fields.One2many(
        'elaf.access.model.restriction', 'profile_id', string='Model Restrictions', copy=True)
    hidden_menu_ids = fields.Many2many(
        'ir.ui.menu', 'elaf_access_profile_menu_rel', 'profile_id', 'menu_id', string='Hidden Menus',
        help="These menus and all their sub-menus are hidden for members.")

    restriction_count = fields.Integer(compute='_compute_restriction_count', string='Restrictions')
    elaf_is_pro = fields.Boolean(compute='_compute_elaf_is_pro', string='Pro Edition')
    summary_html = fields.Html(compute='_compute_summary_html', string='Restriction Summary', sanitize=False)

    _sql_constraints = [('name_uniq', 'unique(name)', 'A profile with this name already exists.')]

    # ------------------------------------------------------------------ computes
    @api.depends('group_id.users')
    def _compute_user_ids(self):
        for profile in self:
            users = profile.sudo().group_id.users
            profile.user_ids = users
            profile.user_count = len(users)

    def _inverse_user_ids(self):
        for profile in self:
            profile._elaf_set_users(profile.user_ids)

    def _search_user_ids(self, operator, value):
        groups = self.env['res.groups'].sudo().search([('users', operator, value)])
        return [('group_id', 'in', groups.ids)]

    def _elaf_restriction_items(self):
        """Plain-language list of this profile's restrictions: [(kind, text)]."""
        self.ensure_one()
        _ = self.env._
        items = []
        labels = dict(self.env['elaf.access.model.restriction']._elaf_operation_labels())
        for line in self.model_restriction_ids:
            denied = [labels[op] for op, fname in MODEL_OPERATION_FIELDS if line[fname]]
            if denied:
                items.append(('model', _("%(model)s: no %(ops)s", model=line.model_id.name, ops=", ".join(denied))))
        if self.deny_export_all:
            items.append(('export', _("No export on any model")))
        if self.deny_import_all:
            items.append(('import', _("No import on any model")))
        for menu in self.hidden_menu_ids:
            items.append(('menu', _("Menu hidden: %s", menu.complete_name or menu.name)))
        if self.readonly_user:
            items.append(('readonly', _("Read-only user (chatter allowed)") if self.allow_chatter
                          else _("Read-only user (no chatter)")))
        if self.disable_debug:
            items.append(('debug', _("Developer mode disabled")))
        return items

    @api.depends('model_restriction_ids', 'hidden_menu_ids', 'readonly_user', 'disable_debug',
                 'deny_export_all', 'deny_import_all')
    def _compute_elaf_is_pro(self):
        is_pro = self.env['elaf.access.edition']._elaf_access_is_pro()
        for profile in self:
            profile.elaf_is_pro = is_pro

    def _compute_restriction_count(self):
        for profile in self:
            profile.restriction_count = len(profile._elaf_restriction_items())

    @api.depends('model_restriction_ids', 'hidden_menu_ids', 'readonly_user', 'allow_chatter',
                 'disable_debug', 'deny_export_all', 'deny_import_all', 'group_id.users')
    def _compute_summary_html(self):
        for profile in self:
            items = profile._elaf_restriction_items()
            if not items:
                profile.summary_html = Markup('<p class="text-muted">%s</p>') % self.env._(
                    "No restriction yet: members can do everything their groups allow.")
                continue
            rows = Markup('').join(Markup('<li>%s</li>') % escape(text) for _kind, text in items)
            profile.summary_html = Markup('<ul class="mb-0">%s</ul>') % rows

    # ------------------------------------------------------------------ constraints
    @api.constrains('company_ids', 'active')
    def _check_lite_company(self):
        edition = self.env['elaf.access.edition']
        if edition._elaf_access_is_pro():
            return
        for profile in self:
            if len(profile.company_ids) != 1:
                raise ValidationError(self.env._(
                    "Profile «%(profile)s»: the Lite edition applies each profile to exactly one company. "
                    "The Pro edition supports multi-company profiles.", profile=profile.name))
        companies = self.sudo().with_context(active_test=False).search([]).company_ids
        if len(companies) > 1:
            raise ValidationError(self.env._(
                "The Lite edition works with one company: %(company)s. "
                "The Pro edition supports profiles for several companies.",
                company=self.sudo().with_context(active_test=False).search([], order='id', limit=1).company_ids[:1].name))

    # ------------------------------------------------------------------ CRUD
    @api.model_create_multi
    def create(self, vals_list):
        edition = self.env['elaf.access.edition']
        before = edition._elaf_snapshot()
        users_list = [vals.pop('user_ids', None) for vals in vals_list]
        profiles = super().create(vals_list)
        for profile, users in zip(profiles, users_list):
            # sudo: the technical group is created and owned by the profile; profile
            # managers have no right on res.groups, and this group grants nothing.
            group = self.env['res.groups'].sudo().create({
                'name': self.env._("Access Studio: %s", profile.name),
                'comment': self.env._("Technical group of the Access Studio profile «%s». "
                                      "Managed by Access Studio; do not edit.", profile.name),
                'elaf_access_profile_id': profile.id,
            })
            profile.sudo().write({'group_id': group.id})
            if users:
                profile.write({'user_ids': users})
        profiles._elaf_after_change(before)
        for profile in profiles:
            profile._elaf_audit('profile_created', self.env._("Profile created."))
        return profiles

    def write(self, vals):
        edition = self.env['elaf.access.edition']
        before = edition._elaf_snapshot()
        lines_before = {p.id: p._elaf_restriction_items() for p in self} if self._elaf_vals_touch_lines(vals) else None
        res = super(ElafAccessProfile, self.with_context(elaf_access_in_profile_write=True)).write(vals)
        if 'name' in vals:
            for profile in self.filtered('group_id'):
                profile.group_id.sudo().name = self.env._("Access Studio: %s", profile.name)
        if lines_before is not None:
            for profile in self:
                profile._elaf_log_restriction_diff(lines_before.get(profile.id, []))
        self._elaf_after_change(before)
        return res

    def unlink(self):
        groups = self.sudo().group_id
        for profile in self:
            profile._elaf_audit('profile_deleted', self.env._("Profile «%s» deleted.", profile.name))
        res = super().unlink()
        # sudo: remove the technical groups owned by the deleted profiles.
        groups.write({'users': [Command.clear()]})
        groups.unlink()
        self.env['elaf.access.engine']._elaf_invalidate()
        return res

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        for profile, vals in zip(self, vals_list):
            if not (default or {}).get('name'):
                vals['name'] = self.env._("%s (copy)", profile.name)
        return vals_list

    @api.model
    def _elaf_vals_touch_lines(self, vals):
        return any(key in vals for key in (
            'model_restriction_ids', 'hidden_menu_ids', 'readonly_user', 'allow_chatter', 'disable_debug',
            'deny_export_all', 'deny_import_all'))

    def _elaf_after_change(self, before=()):
        """Lite limits, company check and immediate cache invalidation after a change."""
        self.env['elaf.access.edition']._elaf_check_limits(*before)
        self.env['elaf.access.engine']._elaf_invalidate()

    # ------------------------------------------------------------------ members
    def _elaf_set_users(self, users):
        """Set the members of the profile (users of its technical group)."""
        self.ensure_one()
        users = users.filtered(lambda u: not u.share)
        group = self.sudo().group_id
        if not group:
            return
        before = group.users
        added, removed = users - before, before - users
        if not added and not removed:
            return
        self._elaf_check_member_change(added, removed)
        # sudo: membership of the profile's own technical group (no rights are granted).
        group.write({'users': [Command.link(u.id) for u in added] + [Command.unlink(u.id) for u in removed]})
        if added:
            self._elaf_audit('users_added', self.env._("Users added: %s", ", ".join(added.mapped('name'))),
                             users=added)
        if removed:
            self._elaf_audit('users_removed', self.env._("Users removed: %s", ", ".join(removed.mapped('name'))),
                             users=removed)

    def _elaf_check_member_change(self, added, removed):
        """Hook: Pro checks segregation of duties and administrator safety here."""
        return True

    def action_add_users(self, user_ids):
        self.ensure_one()
        self.write({'user_ids': [Command.link(uid) for uid in user_ids]})

    # ------------------------------------------------------------------ history
    def _elaf_audit(self, event, message, users=None, **kwargs):
        """Lite: change history in the profile chatter. Pro adds the audit log."""
        for profile in self:
            if profile.exists():
                profile.sudo().message_post(body=message, message_type='notification',
                                            subtype_xmlid='mail.mt_note')

    def _elaf_log_restriction_diff(self, before_items):
        self.ensure_one()
        after = self._elaf_restriction_items()
        before_set, after_set = set(before_items), set(after)
        added = [text for _kind, text in after if (_kind, text) not in before_set]
        removed = [text for _kind, text in before_items if (_kind, text) not in after_set]
        if not added and not removed:
            return
        parts = []
        if added:
            parts.append(Markup('<p>%s</p><ul>%s</ul>') % (
                self.env._("Restrictions added:"), Markup('').join(Markup('<li>%s</li>') % t for t in added)))
        if removed:
            parts.append(Markup('<p>%s</p><ul>%s</ul>') % (
                self.env._("Restrictions removed:"), Markup('').join(Markup('<li>%s</li>') % t for t in removed)))
        self._elaf_audit('restrictions_changed', Markup('').join(parts))

    # ------------------------------------------------------------------ engine
    def _elaf_applies_to_admins(self):
        """Lite: profiles never restrict members of the Settings (administrator) group."""
        return False

    def _elaf_merge_into(self, merged):
        """Add this profile's restrictions to a compiled set (deny wins)."""
        self.ensure_one()
        pid = self.id
        merged['profiles'][pid] = self.name
        for line in self.model_restriction_ids:
            ops = merged['ops'].setdefault(line.model_id.model, {})
            for operation, fname in MODEL_OPERATION_FIELDS:
                if line[fname]:
                    ops.setdefault(operation, pid)
        if self.deny_export_all:
            merged['all_ops'].setdefault('export', pid)
        if self.deny_import_all:
            merged['all_ops'].setdefault('import', pid)
        if self.readonly_user:
            merged['readonly'] = merged['readonly'] or pid
            prior = True if merged['allow_chatter'] is None else merged['allow_chatter']
            merged['allow_chatter'] = prior and self.allow_chatter
        if self.disable_debug:
            merged['nodebug'] = merged['nodebug'] or pid
        if self.hidden_menu_ids:
            menus = self.env['ir.ui.menu'].sudo().with_context(active_test=False).search(
                [('id', 'child_of', self.hidden_menu_ids.ids)])
            merged['menus'] = merged['menus'] | frozenset(menus.ids)
        return merged

    # ------------------------------------------------------------------ UI
    def action_open_users(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Users of %s", self.name),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.user_ids.ids)],
            'context': {'create': False},
        }


class ElafAccessModelRestriction(models.Model):
    _name = 'elaf.access.model.restriction'
    _description = 'Access Profile: Model Restriction'
    _order = 'profile_id, model_id'

    profile_id = fields.Many2one('elaf.access.profile', required=True, ondelete='cascade', index=True)
    model_id = fields.Many2one(
        'ir.model', string='Model', required=True, ondelete='cascade',
        domain=[('transient', '=', False)])
    model = fields.Char(related='model_id.model', store=True, string='Technical Name')
    deny_read = fields.Boolean('No Read', help="Members cannot read or search this model.")
    deny_create = fields.Boolean('No Create')
    deny_write = fields.Boolean('No Modify')
    deny_unlink = fields.Boolean('No Delete')
    deny_export = fields.Boolean('No Export')
    deny_import = fields.Boolean('No Import')
    deny_archive = fields.Boolean('No Archive', help="Members cannot archive or unarchive records.")
    deny_copy = fields.Boolean('No Duplicate')

    _sql_constraints = [
        ('profile_model_uniq', 'unique(profile_id, model_id)', 'A model can appear only once per profile.')]

    @api.model
    def _elaf_operation_labels(self):
        _ = self.env._
        return [
            ('read', _("read")), ('create', _("create")), ('write', _("modify")), ('unlink', _("delete")),
            ('export', _("export")), ('import', _("import")), ('archive', _("archive")),
            ('copy', _("duplicate")),
        ]

    @api.constrains('model_id')
    def _check_model(self):
        for line in self:
            if _is_protected_model(line.model_id.model):
                raise ValidationError(self.env._(
                    "The model %(model)s cannot be restricted: login, the web client or Access Studio "
                    "itself depend on it.", model=line.model_id.model))

    @api.model_create_multi
    def create(self, vals_list):
        edition = self.env['elaf.access.edition']
        usage_before = edition._elaf_snapshot()
        profiles_before = self._elaf_profiles_items(vals_list)
        lines = super().create(vals_list)
        edition._elaf_check_limits(*usage_before)
        lines._elaf_after_line_change(profiles_before)
        return lines

    def write(self, vals):
        edition = self.env['elaf.access.edition']
        usage_before = edition._elaf_snapshot()
        before = {p.id: p._elaf_restriction_items() for p in self.profile_id}
        res = super().write(vals)
        edition._elaf_check_limits(*usage_before)
        self._elaf_after_line_change(before)
        return res

    def unlink(self):
        profiles = self.profile_id
        before = {p.id: p._elaf_restriction_items() for p in profiles}
        res = super().unlink()
        for profile in profiles.exists():
            profile._elaf_log_restriction_diff(before.get(profile.id, []))
        self.env['elaf.access.engine']._elaf_invalidate()
        return res

    def _elaf_profiles_items(self, vals_list):
        ids = {vals.get('profile_id') for vals in vals_list if vals.get('profile_id')}
        return {p.id: p._elaf_restriction_items() for p in self.env['elaf.access.profile'].browse(list(ids))}

    def _elaf_after_line_change(self, before):
        # Inside a profile write the profile logs the diff itself.
        if not self.env.context.get('elaf_access_in_profile_write'):
            for profile in self.profile_id:
                profile._elaf_log_restriction_diff(before.get(profile.id, []))
        self.env['elaf.access.engine']._elaf_invalidate()


class ResGroups(models.Model):
    _inherit = 'res.groups'

    elaf_access_profile_id = fields.Many2one(
        'elaf.access.profile', string='Access Studio Profile', index=True, ondelete='set null', copy=False)

    def write(self, vals):
        profile_groups = self.filtered('elaf_access_profile_id')
        if not profile_groups or 'users' not in vals:
            return super().write(vals)
        edition = self.env['elaf.access.edition']
        before = edition._elaf_snapshot()
        res = super().write(vals)
        edition._elaf_check_limits(*before)
        self.env['elaf.access.engine']._elaf_invalidate()
        return res


class ResUsers(models.Model):
    _inherit = 'res.users'

    elaf_access_profile_ids = fields.Many2many(
        'elaf.access.profile', string='Access Profiles', compute='_compute_elaf_access_profile_ids',
        search='_search_elaf_access_profile_ids')

    def _compute_elaf_access_profile_ids(self):
        Profile = self.env['elaf.access.profile'].sudo()
        for user in self:
            user.elaf_access_profile_ids = Profile.search([('group_id', 'in', user.sudo().groups_id.ids)])

    def _search_elaf_access_profile_ids(self, operator, value):
        if operator not in ('in', 'not in', 'any', 'not any'):
            return NotImplemented
        profiles = self.env['elaf.access.profile'].sudo().with_context(active_test=False)
        if operator in ('in', 'not in'):
            profiles = profiles.browse(value)
        else:
            profiles = profiles.search(value)
        groups = profiles.group_id
        if operator in ('in', 'any'):
            return [('groups_id', 'in', groups.ids)]
        return [('groups_id', 'not in', groups.ids)]

    @api.model
    def _elaf_normalize_group_vals(self, vals):
        """The user form of Odoo 17/18 writes groups through reified fields (in_group_*,
        sel_groups_*); convert them to ``groups_id`` so every group change is seen here."""
        if any(is_reified_group(key) for key in vals):
            vals = self._remove_reified_groups(vals)
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._elaf_normalize_group_vals(vals) for vals in vals_list]
        if not any('groups_id' in vals for vals in vals_list):
            return super().create(vals_list)
        edition = self.env['elaf.access.edition']
        before = edition._elaf_snapshot()
        users = super().create(vals_list)
        edition._elaf_check_limits(*before)
        self.env['elaf.access.engine']._elaf_invalidate()
        return users

    def write(self, vals):
        vals = self._elaf_normalize_group_vals(vals)
        if 'groups_id' not in vals and 'active' not in vals:
            res = super().write(vals)
            if 'company_ids' in vals or 'company_id' in vals:
                self.env['elaf.access.engine']._elaf_invalidate()
            return res
        edition = self.env['elaf.access.edition']
        before = edition._elaf_snapshot()
        res = super().write(vals)
        edition._elaf_check_limits(*before)
        self.env['elaf.access.engine']._elaf_invalidate()
        return res
