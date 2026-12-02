from odoo import api, fields, models
from odoo.tools import html2plaintext
from odoo.exceptions import AccessError

from .access_edition import LITE_MAX_ACTIVE_PROFILES, LITE_MAX_MODELS, LITE_MAX_USERS, PRO_URL, SUPPORT_EMAIL

FIRST_PROMPT_KEY = 'elaf_access_studio_lite.first_prompt_done'


class ElafAccessProfileDashboard(models.Model):
    _inherit = 'elaf.access.profile'

    @api.model
    def _elaf_check_dashboard_access(self):
        if not self.env.user.has_group('elaf_access_studio_lite.group_access_user'):
            raise AccessError(self.env._("You need the Access Studio / User access right."))

    @api.model
    def _elaf_fmt_dt(self, value):
        if not value:
            return ''
        return fields.Datetime.context_timestamp(self, value).strftime('%Y-%m-%d %H:%M')

    @api.model
    def _elaf_internal_users_domain(self):
        return [('share', '=', False), ('active', '=', True)]

    @api.model
    def _elaf_message_text(self, message):
        """Plain text of a chatter note, one item per list entry ('; ' separated)."""
        text = html2plaintext(message.body or '')
        items = [line.strip().lstrip('*').strip() for line in text.splitlines()]
        return '; '.join(item for item in items if item)

    @api.model
    def _elaf_recent_changes(self, limit=10):
        """Lite: the latest notes in the profiles' chatter (Pro uses the audit log)."""
        messages = self.env['mail.message'].sudo().search(
            [('model', '=', 'elaf.access.profile'), ('message_type', 'in', ('notification', 'comment'))],
            order='id desc', limit=limit)
        profiles = self.with_context(active_test=False).browse(messages.mapped('res_id')).exists()
        names = {p.id: p.name for p in profiles}
        return [{
            'id': msg.id,
            'profile_id': msg.res_id,
            'profile': names.get(msg.res_id, self.env._("(deleted profile)")),
            'what': self._elaf_message_text(msg) or (msg.tracking_value_ids and self.env._("Settings changed")) or '',
            'who': msg.author_id.name or '',
            'date': self._elaf_fmt_dt(msg.date),
        } for msg in messages]

    @api.model
    def get_dashboard_data(self, filters=None):
        self._elaf_check_dashboard_access()
        _ = self.env._
        edition = self.env['elaf.access.edition']
        usage = edition._elaf_usage()
        profiles = self.search([])
        groups = profiles.sudo().group_id
        Users = self.env['res.users']
        covered_dom = [('group_ids', 'in', groups.ids)] + self._elaf_internal_users_domain()
        uncovered_dom = [('group_ids', 'not in', groups.ids)] + self._elaf_internal_users_domain()
        covered_count = Users.search_count(covered_dom)
        uncovered = Users.search(uncovered_dom, order='name', limit=10)
        uncovered_count = Users.search_count(uncovered_dom)
        restrictions = sum(profiles.mapped('restriction_count'))
        kpis = [
            {'key': 'profiles', 'label': _("Active Profiles"), 'display': str(len(profiles)),
             'hint': _("Profiles enforcing restrictions now"), 'tone': '',
             'action': {'res_model': 'elaf.access.profile', 'domain': [('id', 'in', profiles.ids)]}},
            {'key': 'users', 'label': _("Users Covered"), 'display': str(covered_count),
             'hint': _("Internal users in at least one profile"), 'tone': 'ok' if covered_count else '',
             'action': {'res_model': 'res.users', 'domain': covered_dom}},
            {'key': 'restrictions', 'label': _("Restrictions in Force"), 'display': str(restrictions),
             'hint': _("Model, menu and user restrictions of active profiles"), 'tone': '',
             'action': {'res_model': 'elaf.access.profile', 'domain': [('id', 'in', profiles.ids)]}},
            {'key': 'uncovered', 'label': _("Users Without Profile"), 'display': str(uncovered_count),
             'hint': _("Internal users no profile restricts"), 'tone': 'warn' if uncovered_count else 'ok',
             'action': {'res_model': 'res.users', 'domain': uncovered_dom}},
        ]
        data = {
            'kpis': kpis,
            'uncovered': [{
                'id': user.id, 'name': user.name, 'login': user.login,
                'last_login': self._elaf_fmt_dt(user.login_date),
            } for user in uncovered],
            'uncovered_count': uncovered_count,
            'uncovered_domain': uncovered_dom,
            'recent': self._elaf_recent_changes(),
            'profiles': [{
                'id': p.id, 'name': p.name, 'users': p.user_count, 'restrictions': p.restriction_count,
                'readonly': p.readonly_user, 'nodebug': p.disable_debug,
            } for p in profiles[:12]],
            'is_manager': self.env.user.has_group('elaf_access_studio_lite.group_access_manager'),
            'usage': usage,
            'milestone': self._elaf_milestone(usage),
            'locked_features': [] if usage['is_pro'] else self._elaf_pro_feature_labels(),
            'pro_kpis': [],
            'pro_panels': {},
        }
        return self._elaf_dashboard_extend(data)

    @api.model
    def _elaf_dashboard_extend(self, data):
        """Hook: Pro adds its KPIs and panels."""
        return data

    @api.model
    def _elaf_milestone(self, usage):
        """Non-intrusive conversion prompt (FREEMIUM_SPEC §A.5); never on normal ERP screens."""
        if usage['is_pro'] or not usage['caps_enabled']:
            return False
        if usage['exhausted']:
            return 'exhausted'
        if usage['pct'] >= 80:
            return 'warn'
        ICP = self.env['ir.config_parameter'].sudo()
        if usage['profiles_used'] and not ICP.get_param(FIRST_PROMPT_KEY):
            # sudo: a one-time UI flag, not configuration.
            ICP.set_param(FIRST_PROMPT_KEY, '1')
            return 'first'
        return False

    @api.model
    def _elaf_pro_feature_labels(self):
        _ = self.env._
        return [
            _("Read-only users and disabling developer mode"),
            _("Deny import, archive and duplicate"),
            _("Field access: invisible or read-only fields"),
            _("Record rules per profile"),
            _("Block buttons, server actions and reports"),
            _("Chatter controls"),
            _("Effective-access simulator and user comparison"),
            _("Segregation of duties rules and report"),
            _("Append-only audit log and denial log"),
            _("Temporary access with automatic revoke"),
            _("Profile templates"),
            _("Multi-company, unlimited profiles and users"),
        ]

    @api.model
    def get_edition_comparison(self):
        self._elaf_check_dashboard_access()
        _ = self.env._
        usage = self.env['elaf.access.edition']._elaf_usage()
        profiles = self.search([])
        lines = profiles.model_restriction_ids
        yes, no = True, False
        features = [
            (_("Access profiles enforced on the server (UI, RPC, API, imports)"), yes, yes),
            (_("Deny read / create / modify / delete per model"), yes, yes),
            (_("Deny export"), yes, yes),
            (_("Hide menus"), yes, yes),
            (_("Active profiles"), str(LITE_MAX_ACTIVE_PROFILES), _("Unlimited")),
            (_("Users across all profiles"), str(LITE_MAX_USERS), _("Unlimited")),
            (_("Restricted models"), str(LITE_MAX_MODELS), _("Unlimited")),
            (_("Read-only users"), no, yes),
            (_("Disable developer mode"), no, yes),
            (_("Deny import, archive and duplicate"), no, yes),
            (_("Companies"), _("One"), _("Multi-company")),
            (_("Field access: invisible or read-only fields"), no, yes),
            (_("Record rules per profile"), no, yes),
            (_("Block buttons, server actions and reports"), no, yes),
            (_("Chatter controls and UI hiding (filters, group-bys)"), no, yes),
            (_("Effective-access simulator and user comparison"), no, yes),
            (_("Segregation of duties rules and report"), no, yes),
            (_("Append-only audit log and denial log"), no, yes),
            (_("Temporary access with automatic revoke"), no, yes),
            (_("Profile templates and administrator safety check"), no, yes),
            (_("Point of Sale guards (bundled POS bridge)"), no, yes),
        ]
        return {
            'usage': usage,
            'pro_url': PRO_URL,
            'support_email': SUPPORT_EMAIL,
            'features': [{'label': f[0], 'lite': f[1], 'pro': f[2]} for f in features],
            'limits': [
                _("One company: every profile applies to the same single company."),
                _("%s active profile.", LITE_MAX_ACTIVE_PROFILES),
                _("Up to %s users.", LITE_MAX_USERS),
                _("Up to %s restricted models.", LITE_MAX_MODELS),
                _("Read-only users, disabling developer mode, and denying import, archive or duplicate need Pro."),
                _("Existing profiles keep enforcing when a limit is reached and can always be edited or removed."),
            ],
            'value': {
                'profiles': len(profiles),
                'users': len(profiles.sudo().group_id.user_ids.filtered('active')),
                'models': len(lines.mapped('model_id')),
                'restrictions': sum(profiles.mapped('restriction_count')),
                'menus': len(profiles.hidden_menu_ids),
                'readonly': len(profiles.filtered('readonly_user')),
            },
        }
