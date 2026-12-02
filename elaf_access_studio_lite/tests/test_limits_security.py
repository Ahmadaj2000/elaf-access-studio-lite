from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.elaf_access_studio_lite import uninstall_hook
from odoo.addons.elaf_access_studio_lite.models import access_edition
from odoo.addons.elaf_access_studio_lite.models.access_edition import ElafAccessEdition

from .common import AccessCommon


def lite_only(test):
    """Lite-limit tests are skipped when the Pro edition is installed (limits removed)."""
    def wrapper(self):
        if self.env['elaf.access.edition']._elaf_access_is_pro():
            self.skipTest("Pro edition installed: Lite limits do not apply")
        return test(self)
    wrapper.__name__ = test.__name__
    wrapper.__doc__ = test.__doc__
    return wrapper


@tagged('post_install', '-at_install')
class TestLiteLimits(AccessCommon):
    elaf_lite_limits = True

    def _extra_users(self, count, prefix='as_extra'):
        return [new_test_user(self.env, login='%s%s' % (prefix, i), groups='base.group_user',
                              company_id=self.company.id, company_ids=[Command.set(self.company.ids)])
                for i in range(count)]

    def _models(self, count):
        names = ['res.partner', 'res.partner.category', 'res.partner.bank', 'res.bank', 'res.country.state',
                 'res.partner.industry', 'mail.activity.type', 'res.partner.title', 'mail.template']
        models = self.env['ir.model']
        for name in names:
            models |= self.env['ir.model']._get(name)
        self.assertGreaterEqual(len(models), count)
        return models[:count]

    @lite_only
    def test_second_active_profile_refused(self):
        first = self._profile('One', lines=[self._line(deny_write=True)])
        with self.assertRaisesMsg(UserError, 'allows 1 active profile'):
            self._profile('Two')
        # Archiving the profile frees the slot; unarchiving it again is refused.
        first.with_user(self.manager).action_archive()
        second = self._profile('Two')
        self.assertTrue(second.active)
        with self.assertRaisesMsg(UserError, 'allows 1 active profile'):
            first.with_user(self.manager).action_unarchive()

    @lite_only
    def test_fourth_user_refused_and_existing_enforcement_keeps_working(self):
        users = self._extra_users(2)
        profile = self._profile('Three users', users=[self.clerk] + users, lines=[self._line(deny_write=True)])
        self.assertEqual(profile.user_count, 3)
        with self.assertRaisesMsg(UserError, 'up to 3 users'):
            profile.with_user(self.manager).write({'user_ids': [Command.link(self.clerk2.id)]})
        # through the user form as well
        with self.assertRaisesMsg(UserError, 'up to 3 users'):
            self.clerk2.write({'groups_id': [Command.link(profile.group_id.id)]})
        # at the limit, enforcement continues and editing/removing stays possible
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'x'})
        profile.with_user(self.manager).write({'user_ids': [Command.unlink(users[0].id)]})
        profile.with_user(self.manager).write({'user_ids': [Command.link(self.clerk2.id)]})
        self.assertEqual(profile.user_count, 3)

    @lite_only
    def test_sixth_model_refused(self):
        models = self._models(6)
        profile = self._profile('Five models', lines=[{'model_id': m.id, 'deny_write': True} for m in models[:5]])
        with self.assertRaisesMsg(UserError, 'up to 5 models'):
            profile.with_user(self.manager).write({'model_restriction_ids': [
                Command.create({'model_id': models[5].id, 'deny_write': True})]})
        with self.assertRaisesMsg(UserError, 'up to 5 models'):
            self.env['elaf.access.model.restriction'].with_user(self.manager).create(
                {'profile_id': profile.id, 'model_id': models[5].id, 'deny_unlink': True})
        # Changing the flags of an existing line is fine.
        profile.model_restriction_ids[:1].with_user(self.manager).write({'deny_unlink': True})

    @lite_only
    def test_pro_options_refused(self):
        with self.assertRaisesMsg(UserError, 'Pro edition'):
            self._profile('Auditor', users=[self.clerk], readonly_user=True)
        profile = self._profile('Plain', users=[self.clerk], lines=[self._line(deny_write=True)])
        for vals in ({'readonly_user': True}, {'disable_debug': True}, {'deny_import_all': True}):
            with self.assertRaisesMsg(UserError, 'Pro edition'):
                profile.with_user(self.manager).write(vals)
        line = profile.model_restriction_ids
        for flag in ('deny_import', 'deny_archive', 'deny_copy'):
            with self.assertRaisesMsg(UserError, 'Pro edition'):
                line.with_user(self.manager).write({flag: True})
        # Lite options stay available.
        line.with_user(self.manager).write({'deny_export': True, 'deny_unlink': True})
        profile.with_user(self.manager).write({'deny_export_all': True})
        self.assertFalse(profile.elaf_is_pro)

    @lite_only
    def test_over_limit_state_can_only_go_down(self):
        """Never hostage: rows above the limits (e.g. after uninstalling Pro) keep enforcing,
        can be edited and reduced, and Pro options already on can be switched off."""
        users = self._extra_users(4)
        with patch.object(ElafAccessEdition, '_elaf_lite_limited', return_value=False):
            profile = self._profile('Big', users=[self.clerk] + users, readonly_user=True, disable_debug=True,
                                    lines=[self._line(deny_write=True, deny_copy=True)])
            self._profile('Second')
        self.assertEqual(profile.user_count, 5)
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'x'})
        profile.with_user(self.manager).write({'name': 'Big renamed'})
        profile.with_user(self.manager).write({'user_ids': [Command.unlink(users[0].id)]})
        self.assertEqual(profile.user_count, 4)
        profile.with_user(self.manager).write({'disable_debug': False})
        profile.model_restriction_ids.with_user(self.manager).write({'deny_copy': False})
        with self.assertRaisesMsg(UserError, 'Pro edition'):
            profile.with_user(self.manager).write({'disable_debug': True})

    @lite_only
    def test_second_company_refused(self):
        other = self.env['res.company'].create({'name': 'Access Second Co'})
        main = self._profile('Main company')
        main.with_user(self.manager).action_archive()
        Profile = self.env['elaf.access.profile']  # superuser: sees both companies
        with self.assertRaisesMsg(ValidationError, 'one company'):
            Profile.create({'name': 'Other company', 'company_ids': [Command.set(other.ids)]})
        with self.assertRaisesMsg(ValidationError, 'one company'):
            Profile.create({'name': 'Both', 'company_ids': [Command.set((self.company | other).ids)]})

    @lite_only
    def test_caps_switch_turns_quantity_caps_off(self):
        with patch.object(access_edition, 'ELAF_USAGE_CAPS_ENABLED', False):
            self._profile('One', users=[self.clerk, self.clerk2] + self._extra_users(2))
            self._profile('Two')
            self.assertFalse(self.env['elaf.access.edition']._elaf_usage()['caps_enabled'])
            # The Pro-only options are a functional limit: the switch does not open them.
            with self.assertRaisesMsg(UserError, 'Pro edition'):
                self._profile('Three', readonly_user=True)

    @lite_only
    def test_usage_summary_is_real(self):
        self._profile('One', users=[self.clerk, self.clerk2], lines=[self._line(deny_write=True)])
        usage = self.env['elaf.access.edition']._elaf_usage()
        self.assertEqual((usage['profiles_used'], usage['users_used'], usage['models_used']), (1, 2, 1))
        self.assertEqual((usage['profiles_limit'], usage['users_limit'], usage['models_limit']), (1, 3, 5))
        self.assertEqual(usage['company'], self.company.name)
        # One profile out of one: the Lite edition is fully used.
        self.assertTrue(usage['exhausted'])


@tagged('post_install', '-at_install')
class TestSecurityAndUi(AccessCommon):

    def test_only_managers_configure(self):
        profile = self._profile('Configured by manager', users=[self.clerk])
        # A plain user cannot see profiles at all.
        with self.assertRaises(AccessError):
            self.env['elaf.access.profile'].with_user(self.clerk2).search([])
        # A viewer reads but cannot change anything.
        self.assertEqual(self.env['elaf.access.profile'].with_user(self.viewer).search([]), profile)
        with self.assertRaises(AccessError):
            profile.with_user(self.viewer).write({'name': 'hacked'})
        with self.assertRaises(AccessError):
            self.env['elaf.access.profile'].with_user(self.viewer).create({'name': 'x'})
        with self.assertRaises(AccessError):
            profile.with_user(self.viewer).unlink()
        # The technical group is not editable by the manager directly.
        with self.assertRaises(AccessError):
            profile.group_id.with_user(self.manager).write({'name': 'renamed'})

    def test_profile_group_is_technical_and_follows_the_profile(self):
        profile = self._profile('Cashier', users=[self.clerk])
        group = profile.group_id
        self.assertTrue(group)
        self.assertFalse(group.category_id, "not shown in the normal user form")
        self.assertEqual(group.elaf_access_profile_id, profile)
        self.assertFalse(group.get_external_id()[group.id])
        self.assertIn(self.clerk, group.users)
        profile.with_user(self.manager).write({'name': 'Senior Cashier'})
        self.assertIn('Senior Cashier', group.name)
        profile.with_user(self.manager).unlink()
        self.assertFalse(group.exists())

    def test_history_in_chatter(self):
        profile = self._profile('Tracked', users=[self.clerk], lines=[self._line(deny_write=True)])
        profile.with_user(self.manager).write({'user_ids': [Command.link(self.clerk2.id)],
                                               'disable_debug': True})
        bodies = ' '.join(profile.message_ids.mapped('body'))
        self.assertIn('Users added', bodies)
        self.assertIn('Restrictions added', bodies)
        self.assertIn('Developer mode disabled', bodies)

    def test_summary_lists_restrictions(self):
        profile = self._profile('Summary', lines=[self._line(deny_write=True, deny_export=True)],
                                readonly_user=True, disable_debug=True)
        self.assertEqual(profile.restriction_count, 3)
        self.assertIn('no modify, export', profile.summary_html)

    def test_dashboard_and_comparison_use_real_data(self):
        self._profile('Dash', users=[self.clerk], lines=[self._line(deny_write=True)], readonly_user=True)
        data = self.env['elaf.access.profile'].with_user(self.viewer).get_dashboard_data({})
        kpis = {k['key']: k for k in data['kpis']}
        self.assertEqual(kpis['profiles']['display'], '1')
        self.assertEqual(kpis['users']['display'], '1')
        self.assertEqual(kpis['restrictions']['display'], '2')
        self.assertNotIn(self.clerk.id, [u['id'] for u in data['uncovered']])
        self.assertTrue(data['recent'])
        comparison = self.env['elaf.access.profile'].with_user(self.viewer).get_edition_comparison()
        self.assertEqual(comparison['value']['profiles'], 1)
        self.assertEqual(comparison['value']['models'], 1)
        with self.assertRaises(AccessError):
            self.env['elaf.access.profile'].with_user(self.clerk2).get_dashboard_data({})


@tagged('post_install', '-at_install')
class TestPerformanceAndUninstall(AccessCommon):

    def test_lookups_do_not_query_per_call(self):
        self._profile('Perf', users=[self.clerk], lines=[self._line(deny_write=True)], readonly_user=True)
        Partner = self.env['res.partner'].with_user(self.clerk)
        self.assertTrue(Partner.browse().check_access_rights('read', raise_exception=False))  # warm the caches
        self.assertFalse(Partner.browse().check_access_rights('write', raise_exception=False))
        with self.assertQueryCount(0):
            for _i in range(1000):
                Partner.browse().check_access_rights('read', raise_exception=False)
                Partner.browse().check_access_rights('write', raise_exception=False)

    def test_users_without_profile_take_the_fast_path(self):
        Partner = self.env['res.partner'].with_user(self.clerk2)
        self.assertTrue(Partner.browse().check_access_rights('write', raise_exception=False))
        with self.assertQueryCount(0):
            for _i in range(1000):
                Partner.browse().check_access_rights('write', raise_exception=False)

    def test_uninstall_hook_removes_every_effect(self):
        profile = self._profile('Gone', users=[self.clerk], lines=[self._line(deny_write=True)],
                                hidden_menu_ids=[Command.set(self.env.ref('mail.menu_root_discuss').ids)])
        group = profile.group_id
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'x'})
        uninstall_hook(self.env)
        self.assertFalse(group.exists(), "no orphan group left")
        self.partner.with_user(self.clerk).write({'comment': 'free again'})
        self.assertIn(self.env.ref('mail.menu_root_discuss').id,
                      self.env['ir.ui.menu'].with_user(self.clerk)._visible_menu_ids())
