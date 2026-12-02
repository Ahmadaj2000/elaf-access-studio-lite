"""Edition hook and Lite limits of Access Studio.

Access Studio Lite has structural limits (number of active profiles, number of users
covered, one company). They are checked by the ORM when profiles or their members
change. They are not DRM: anyone with SQL access can change local rows.
"""
from odoo import api, models
from odoo.exceptions import UserError

# Store compliance switch (docs/FREEMIUM_SPEC.md §C). When False, the two quantity caps
# (profiles, users) are off; the one-company functional limit stays.
ELAF_USAGE_CAPS_ENABLED = True

# Lite edition limits (Python constants by design: not editable configuration).
LITE_MAX_ACTIVE_PROFILES = 1
LITE_MAX_USERS = 3
LITE_MAX_MODELS = 5
# Restriction options reserved to the Pro edition (functional limit, independent of the
# caps switch). In Lite they cannot be switched on; ones already on (for example after
# uninstalling Pro) keep enforcing and can always be switched off.
PRO_PROFILE_OPTIONS = ('readonly_user', 'disable_debug', 'deny_import_all')
PRO_LINE_OPTIONS = ('deny_import', 'deny_archive', 'deny_copy')
PRO_URL = 'https://apps.odoo.com/apps/modules/20.0/elaf_access_studio'
SUPPORT_EMAIL = 'info@elaf-development.com'


class ElafAccessEdition(models.AbstractModel):
    _name = 'elaf.access.edition'
    _description = 'Access Studio edition helpers'

    @api.model
    def _elaf_access_is_pro(self):
        """Pro overrides this hook and returns True; every Lite limit checks it."""
        return False

    @api.model
    def _elaf_lite_limited(self):
        """True while the Lite limits apply (Pro not installed)."""
        return not self._elaf_access_is_pro()

    @api.model
    def _elaf_caps_active(self):
        return ELAF_USAGE_CAPS_ENABLED and self._elaf_lite_limited()

    @api.model
    def _elaf_pro_only(self, feature):
        """Standard explanation when a Pro-only capability is attempted."""
        raise UserError(self.env._(
            "%(feature)s is available in the Pro edition of Access Studio. "
            "Open Access Studio > Lite vs Pro to compare editions.", feature=feature))

    # ------------------------------------------------------------------ usage
    @api.model
    def _elaf_usage(self):
        """Current usage of the Lite limits, computed from real records."""
        Profile = self.env['elaf.access.profile'].sudo().with_context(active_test=True)
        profiles = Profile.search([])
        users = profiles.mapped('group_id.user_ids').filtered('active')
        companies = profiles.with_context(active_test=False).mapped('company_ids')
        is_pro = self._elaf_access_is_pro()
        caps = self._elaf_caps_active()

        def _pct(used, limit):
            return min(100, round(used * 100.0 / limit)) if limit else 0

        n_models = len(profiles.model_restriction_ids.mapped('model_id'))
        prof_pct = _pct(len(profiles), LITE_MAX_ACTIVE_PROFILES)
        user_pct = _pct(len(users), LITE_MAX_USERS)
        model_pct = _pct(n_models, LITE_MAX_MODELS)
        top = max(prof_pct, user_pct, model_pct)
        return {
            'is_pro': is_pro,
            'caps_enabled': caps,
            'profiles_used': len(profiles),
            'profiles_limit': LITE_MAX_ACTIVE_PROFILES,
            'profiles_pct': prof_pct,
            'users_used': len(users),
            'users_limit': LITE_MAX_USERS,
            'users_pct': user_pct,
            'models_used': n_models,
            'models_limit': LITE_MAX_MODELS,
            'models_pct': model_pct,
            'pct': top,
            'tone': 'bad' if top >= 100 else ('warn' if top >= 80 else ''),
            'exhausted': caps and (len(profiles) >= LITE_MAX_ACTIVE_PROFILES or len(users) >= LITE_MAX_USERS
                                   or n_models >= LITE_MAX_MODELS),
            'company': companies[:1].name or '',
        }

    @api.model
    def _elaf_count_covered_users(self):
        profiles = self.env['elaf.access.profile'].sudo().with_context(active_test=True).search([])
        return len(profiles.mapped('group_id.user_ids').filtered('active'))

    @api.model
    def _elaf_active_profiles(self):
        return self.env['elaf.access.profile'].sudo().with_context(active_test=True).search([])

    @api.model
    def _elaf_count_models(self):
        return len(self._elaf_active_profiles().model_restriction_ids.mapped('model_id'))

    @api.model
    def _elaf_count_pro_options(self):
        """Number of Pro-only options switched on in active profiles."""
        profiles = self._elaf_active_profiles()
        count = sum(1 for profile in profiles for name in PRO_PROFILE_OPTIONS if profile[name])
        count += sum(1 for line in profiles.model_restriction_ids for name in PRO_LINE_OPTIONS if line[name])
        return count

    @api.model
    def _elaf_check_limits(self, before_profiles=None, before_users=None, before_models=None, before_options=None):
        """Raise when an operation increases usage beyond a Lite limit.

        Never hostage: a count that is already above the limit (for example after
        uninstalling Pro) may stay or go down; only increases are refused.
        """
        if not self._elaf_lite_limited():
            return

        def _grew(now, before):
            return before is None or now > before

        if ELAF_USAGE_CAPS_ENABLED:
            n_profiles = len(self._elaf_active_profiles())
            if n_profiles > LITE_MAX_ACTIVE_PROFILES and _grew(n_profiles, before_profiles):
                raise UserError(self.env._(
                    "The Lite edition allows %(limit)s active profile. Archive or delete the existing "
                    "profile first. The Pro edition has unlimited profiles.", limit=LITE_MAX_ACTIVE_PROFILES))
            n_users = self._elaf_count_covered_users()
            if n_users > LITE_MAX_USERS and _grew(n_users, before_users):
                raise UserError(self.env._(
                    "The Lite edition covers up to %(limit)s users (this change would cover %(count)s). "
                    "Remove a user from the profile first. The Pro edition has no limit.",
                    limit=LITE_MAX_USERS, count=n_users))
            n_models = self._elaf_count_models()
            if n_models > LITE_MAX_MODELS and _grew(n_models, before_models):
                raise UserError(self.env._(
                    "The Lite edition restricts up to %(limit)s models (this change would restrict "
                    "%(count)s). The Pro edition has no limit.", limit=LITE_MAX_MODELS, count=n_models))
        n_options = self._elaf_count_pro_options()
        if n_options and _grew(n_options, before_options):
            raise UserError(self.env._(
                "Read-only users, disabling developer mode, and denying import, archive or duplicate "
                "are available in the Pro edition of Access Studio. "
                "Open Access Studio > Lite vs Pro to compare editions."))

    @api.model
    def _elaf_snapshot(self):
        """Usage counts before an operation (for the 'only increases are refused' rule)."""
        if not self._elaf_lite_limited():
            return None, None, None, None
        return (len(self._elaf_active_profiles()), self._elaf_count_covered_users(),
                self._elaf_count_models(), self._elaf_count_pro_options())
