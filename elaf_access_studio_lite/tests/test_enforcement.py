from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import AccessCommon, call_kw


@tagged('post_install', '-at_install')
class TestModelOperations(AccessCommon):
    """R1: deny read / create / write / delete per model, through the ORM and the RPC path."""

    def test_r1_each_operation_denied_orm_and_rpc(self):
        Partner = self.as_user('res.partner')
        partner = self.partner.with_user(self.clerk)
        # Allowed before any profile.
        self.assertTrue(Partner.search([('id', '=', self.partner.id)]))
        partner.write({'comment': 'before'})
        tmp = Partner.create({'name': 'Before profile'})
        tmp.unlink()

        profile = self._profile('Partners locked', users=[self.clerk], lines=[self._line(deny_write=True)])
        line = profile.model_restriction_ids

        # write
        with self.assertRaisesMsg(AccessError, 'Partners locked'):
            partner.write({'comment': 'after'})
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'write',
                    [[self.partner.id], {'comment': 'rpc'}], {})
        self.assertFalse(Partner.browse().check_access_rights('write', raise_exception=False))
        # create
        line.write({'deny_write': False, 'deny_create': True})
        partner.write({'comment': 'write allowed again'})  # cache invalidated immediately
        with self.assertRaisesMsg(AccessError, 'creating'):
            Partner.create({'name': 'Denied'})
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'create', [{'name': 'rpc'}], {})
        # unlink
        line.write({'deny_create': False, 'deny_unlink': True})
        victim = Partner.create({'name': 'Victim'})
        with self.assertRaisesMsg(AccessError, 'deleting'):
            victim.unlink()
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'unlink', [[victim.id]], {})
        # read
        line.write({'deny_unlink': False, 'deny_read': True})
        with self.assertRaisesMsg(AccessError, 'reading'):
            Partner.search([('id', '=', self.partner.id)])
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'read', [[self.partner.id], ['name']], {})
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'search_read', [[]], {'fields': ['name']})

    def test_r1_message_is_clear(self):
        self._profile('Cashier', users=[self.clerk], lines=[self._line(deny_unlink=True)])
        victim = self.env['res.partner'].create({'name': 'Victim'})
        with self.assertRaises(AccessError) as cm:
            victim.with_user(self.clerk).unlink()
        message = str(cm.exception)
        self.assertIn('Access Studio: your profile «Cashier» does not allow deleting Contact', message)
        self.assertIn('Ask an administrator', message)

    def test_r1_other_users_admin_and_superuser_unaffected(self):
        self._profile('Locked', users=[self.clerk, self.admin_user], lines=[self._line(deny_write=True)])
        self.partner.with_user(self.clerk2).write({'comment': 'clerk2 not in profile'})
        self.partner.with_user(self.admin_user).write({'comment': 'administrators are never restricted in Lite'})
        self.partner.with_user(self.clerk).sudo().write({'comment': 'superuser environment'})
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'denied'})

    def test_deny_wins_across_profiles(self):
        self._profile('No create', users=[self.clerk], lines=[self._line(deny_create=True)])
        self._profile('No delete', users=[self.clerk], lines=[self._line(deny_unlink=True)])
        Partner = self.as_user('res.partner')
        with self.assertRaises(AccessError):
            Partner.create({'name': 'x'})
        with self.assertRaises(AccessError):
            self.env['res.partner'].create({'name': 'y'}).with_user(self.clerk).unlink()
        # write is denied by neither profile
        self.partner.with_user(self.clerk).write({'comment': 'still allowed'})

    def test_profile_membership_via_user_form_is_immediate(self):
        profile = self._profile('Locked', lines=[self._line(deny_write=True)])
        self.partner.with_user(self.clerk).write({'comment': 'not a member yet'})
        # Adding the user through the user record (group membership) applies at once.
        self.clerk.write({'groups_id': [Command.link(profile.group_id.id)]})
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'member now'})
        self.assertIn(self.clerk, profile.user_ids)
        profile.with_user(self.manager).write({'user_ids': [Command.unlink(self.clerk.id)]})
        self.partner.with_user(self.clerk).write({'comment': 'removed again'})

    def test_archive_profile_lifts_restrictions(self):
        profile = self._profile('Locked', users=[self.clerk], lines=[self._line(deny_write=True)])
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'x'})
        profile.with_user(self.manager).action_archive()
        self.partner.with_user(self.clerk).write({'comment': 'profile archived'})
        profile.with_user(self.manager).action_unarchive()
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'profile active again'})
        profile.with_user(self.manager).unlink()
        self.partner.with_user(self.clerk).write({'comment': 'profile deleted'})

    def test_protected_models_refused(self):
        from odoo.exceptions import ValidationError
        for model in ('res.users', 'ir.model', 'res.groups', 'elaf.access.profile'):
            with self.assertRaises(ValidationError):
                self._profile('P %s' % model, lines=[{'model_id': self.env['ir.model']._get(model).id,
                                                      'deny_read': True}])


@tagged('post_install', '-at_install')
class TestDataOperations(AccessCommon):
    """R2 export, R3 import, R4 archive / duplicate."""

    def test_r2_export_denied(self):
        self.partner.with_user(self.clerk).export_data(['name'])
        self._profile('No export', users=[self.clerk], lines=[self._line(deny_export=True)])
        with self.assertRaisesMsg(AccessError, 'exporting'):
            self.partner.with_user(self.clerk).export_data(['name'])
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'export_data',
                    [[self.partner.id], ['name']], {})
        # another model is not affected by a per-model line
        self.env['res.partner.category'].create({'name': 'Tag'}).with_user(self.clerk).export_data(['name'])

    def test_r2_export_denied_all_models(self):
        self._profile('No export at all', users=[self.clerk], deny_export_all=True)
        tag = self.env['res.partner.category'].create({'name': 'Tag'})
        with self.assertRaises(AccessError):
            tag.with_user(self.clerk).export_data(['name'])

    def test_r3_import_denied(self):
        Partner = self.as_user('res.partner')
        result = Partner.load(['name'], [['Imported before']])
        self.assertTrue(result['ids'])
        self._profile('No import', users=[self.clerk], lines=[self._line(deny_import=True)])
        with self.assertRaisesMsg(AccessError, 'importing'):
            Partner.load(['name'], [['Imported after']])
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'load', [['name'], [['rpc']]], {})
        self._profile('No import anywhere', users=[self.clerk2], deny_import_all=True)
        with self.assertRaises(AccessError):
            self.env['res.partner.category'].with_user(self.clerk2).load(['name'], [['Tag']])

    def test_r4_archive_and_duplicate_denied(self):
        partner = self.partner.with_user(self.clerk)
        partner.action_archive()
        partner.action_unarchive()
        partner.copy().unlink()
        self._profile('No archive', users=[self.clerk], lines=[self._line(deny_archive=True, deny_copy=True)])
        for attempt in (partner.action_archive, partner.toggle_active,
                        lambda: partner.write({'active': False})):
            with self.assertRaisesMsg(AccessError, 'archiving'):
                attempt()
        self.partner.action_archive()
        with self.assertRaises(AccessError):
            partner.action_unarchive()
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'action_unarchive', [[self.partner.id]], {})
        self.partner.action_unarchive()
        with self.assertRaisesMsg(AccessError, 'duplicating'):
            partner.copy()
        with self.assertRaises(AccessError):
            call_kw(self.env['res.partner'].with_user(self.clerk), 'copy', [[self.partner.id]], {})
        # other writes stay allowed
        partner.write({'comment': 'still editable'})


@tagged('post_install', '-at_install')
class TestMenus(AccessCommon):
    """R5: hidden menus are never sent to the client."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Menu = cls.env['ir.ui.menu']
        action = cls.env['ir.actions.act_window'].create({'name': 'Partners', 'res_model': 'res.partner'})
        cls.root = Menu.create({'name': 'AS Root'})
        cls.folder = Menu.create({'name': 'AS Folder', 'parent_id': cls.root.id})
        cls.leaf = Menu.create({'name': 'AS Leaf', 'parent_id': cls.folder.id,
                                'action': 'ir.actions.act_window,%s' % action.id})
        cls.leaf2 = Menu.create({'name': 'AS Leaf 2', 'parent_id': cls.root.id,
                                 'action': 'ir.actions.act_window,%s' % action.id})

    def _visible(self, user):
        return self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()

    def _loaded(self, user):
        return self.env['ir.ui.menu'].with_user(user).load_menus(False)

    def test_r5_hide_menu_and_children(self):
        menus = (self.root | self.folder | self.leaf | self.leaf2).ids
        self.assertTrue(set(menus) <= self._visible(self.clerk))
        self._profile('Hide root', users=[self.clerk], hidden_menu_ids=[Command.set(self.root.ids)])
        self.assertFalse(set(menus) & self._visible(self.clerk))
        self.assertFalse(set(menus) & {k for k in self._loaded(self.clerk) if isinstance(k, int)})
        self.assertTrue(set(menus) <= self._visible(self.clerk2))

    def test_r5_empty_folders_disappear(self):
        self._profile('Hide leaf', users=[self.clerk], hidden_menu_ids=[Command.set(self.leaf.ids)])
        visible = self._visible(self.clerk)
        self.assertNotIn(self.leaf.id, visible)
        self.assertNotIn(self.folder.id, visible, "a folder without visible action menus is removed")
        self.assertIn(self.root.id, visible, "the root keeps its other child")
        self.assertIn(self.leaf2.id, visible)

    def test_r1_read_denied_hides_menus_of_the_model(self):
        self._profile('No partner read', users=[self.clerk], lines=[self._line(deny_read=True)])
        visible = self._visible(self.clerk)
        self.assertNotIn(self.leaf.id, visible)
        self.assertNotIn(self.root.id, visible)


@tagged('post_install', '-at_install')
class TestArabicMessage(AccessCommon):

    def test_denial_message_is_translated(self):
        lang = self.env['res.lang']._activate_lang('ar_001')
        self.assertTrue(lang)
        self.clerk.lang = 'ar_001'
        self._profile('Cashier', users=[self.clerk], lines=[self._line(deny_unlink=True)])
        victim = self.env['res.partner'].create({'name': 'Victim'})
        with self.assertRaises(AccessError) as cm:
            victim.with_user(self.clerk).with_context(lang='ar_001').unlink()
        self.assertIn('استوديو الصلاحيات: ملف صلاحياتك «Cashier» لا يسمح بـحذف', str(cm.exception))
