import json

from odoo import http
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import HttpSavepointCase

from .common import AccessCommon, SavepointAssertRaises, lift_lite_limits, make_users


@tagged('post_install', '-at_install')
class TestReadOnly(AccessCommon):
    """R6: read-only users."""

    def test_r6_business_changes_denied_reading_allowed(self):
        self._profile('Auditor', users=[self.clerk], readonly_user=True)
        Partner = self.as_user('res.partner')
        self.assertTrue(Partner.search([('id', '=', self.partner.id)]))
        self.assertEqual(self.partner.with_user(self.clerk).read(['name'])[0]['name'], 'Access Test Partner')
        with self.assertRaisesMsg(AccessError, 'Auditor'):
            Partner.create({'name': 'x'})
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).write({'comment': 'x'})
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).unlink()
        with self.assertRaises(AccessError):
            self.env['res.partner.category'].with_user(self.clerk).create({'name': 'Tag'})

    def test_r6_own_preferences_password_and_wizards_still_work(self):
        self._profile('Auditor', users=[self.clerk], readonly_user=True)
        me = self.clerk.with_user(self.clerk)
        me.write({'tz': 'Asia/Amman'})
        self.assertEqual(self.clerk.tz, 'Asia/Amman')
        me.write({'signature': 'Read-only but still me'})
        # Test passwords are derived from the login (make_users: password = login), never literals.
        changed = self.clerk.login + '-changed'
        me.change_password(self.clerk.login, changed)
        # Odoo 14 has no res.users.settings: another own preference written by the user.
        me.write({'notification_type': 'inbox'})
        self.assertEqual(self.clerk.notification_type, 'inbox')
        # A transient wizard (no business effect by itself) can be created (Odoo 14 has no
        # change.password.own: the identity check wizard of every internal user).
        wizard = self.env['res.users.identitycheck'].with_user(self.clerk).create({})
        self.assertEqual(wizard.create_uid, self.clerk)

    def test_r6_chatter_only_when_allowed(self):
        profile = self._profile('Auditor', users=[self.clerk], readonly_user=True)
        partner = self.partner.with_user(self.clerk)
        with self.assertRaises(AccessError):
            partner.message_post(body='Not allowed')
        profile.with_user(self.manager).write({'allow_chatter': True})
        message = partner.message_post(body='Allowed now', message_type='comment')
        self.assertTrue(message)
        activity = partner.activity_schedule('mail.mail_activity_data_todo', summary='Check', user_id=self.clerk.id)
        self.assertTrue(activity)
        with self.assertRaises(AccessError):
            partner.write({'comment': 'still read-only'})

    def test_r6_deny_wins_on_chatter(self):
        self._profile('Auditor A', users=[self.clerk], readonly_user=True, allow_chatter=True)
        self._profile('Auditor B', users=[self.clerk], readonly_user=True, allow_chatter=False)
        with self.assertRaises(AccessError):
            self.partner.with_user(self.clerk).message_post(body='One profile forbids chatter')


@tagged('post_install', '-at_install')
class TestHttpPaths(SavepointAssertRaises, HttpSavepointCase):
    """Read-only users keep a working web client; R1 denied through the real JSON route; R7."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        lift_lite_limits(cls)
        cls.env['elaf.access.profile'].with_context(active_test=False).search([]).unlink()
        users = make_users(cls.env, cls.env.company)
        cls.clerk = users['clerk']
        cls.manager = users['manager']
        cls.partner = cls.env['res.partner'].create({'name': 'HTTP Partner'})

    def _profile(self, **vals):
        vals.setdefault('name', 'HTTP profile')
        vals['user_ids'] = [(6, 0, self.clerk.ids)]
        return self.env['elaf.access.profile'].with_user(self.manager).create(vals)

    def _rpc(self, model, method, args, kwargs=None):
        payload = {'jsonrpc': '2.0', 'method': 'call', 'id': 1,
                   'params': {'model': model, 'method': method, 'args': args, 'kwargs': kwargs or {}}}
        response = self.url_open('/web/dataset/call_kw/%s/%s' % (model, method), data=json.dumps(payload),
                                  headers={'Content-Type': 'application/json'})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_readonly_user_logs_in_and_loads_the_web_client(self):
        self._profile(readonly_user=True, disable_debug=True)
        self.authenticate('as_clerk', 'as_clerk')
        response = self.url_open('/web')
        self.assertEqual(response.status_code, 200)
        self.assertIn('odoo.session_info', response.text)  # Odoo 14 name
        menus = self.url_open('/web/webclient/load_menus/1')  # Odoo 14 route needs a cache key
        self.assertEqual(menus.status_code, 200)
        self.assertEqual(menus.json()['name'], 'root')  # Odoo 14: the root menu itself
        # Reading through the real JSON-RPC route works ...
        result = self._rpc('res.partner', 'search_read', [[['id', '=', self.partner.id]]], {'fields': ['name']})
        self.assertEqual(result['result'][0]['name'], 'HTTP Partner')
        # ... writing does not.
        result = self._rpc('res.partner', 'write', [[self.partner.id], {'comment': 'x'}])
        self.assertIn('error', result)
        self.assertIn('Access Studio', result['error']['data']['message'])
        # Own preferences through the route used by the web client.
        result = self._rpc('res.users', 'write', [[self.clerk.id], {'tz': 'Europe/Brussels'}])
        self.assertTrue(result.get('result'), result)

    def test_r1_denied_through_json_route(self):
        self._profile(model_restriction_ids=[(0, 0, {
            'model_id': self.env['ir.model']._get('res.partner').id, 'deny_unlink': True})])
        victim = self.env['res.partner'].create({'name': 'Victim'})
        self.authenticate('as_clerk', 'as_clerk')
        result = self._rpc('res.partner', 'unlink', [[victim.id]])
        self.assertIn('error', result)
        self.assertIn('deleting', result['error']['data']['message'])
        self.assertTrue(victim.exists())

    def test_r7_developer_mode_forced_off(self):
        self.authenticate('as_clerk', 'as_clerk')
        self.url_open('/web?debug=1')
        self.assertEqual(http.root.session_store.get(self.session.sid).debug, '1')
        self._profile(disable_debug=True)
        self.url_open('/web?debug=1')
        self.assertEqual(http.root.session_store.get(self.session.sid).debug, '')
        self.url_open('/web?debug=assets')
        self.assertEqual(http.root.session_store.get(self.session.sid).debug, '')
