from contextlib import contextmanager
from unittest.mock import patch

from odoo import Command
from odoo import api as _api
from odoo.models import check_method_name
from odoo.tests.common import TransactionCase, new_test_user

from odoo.addons.elaf_access_studio_lite.models.access_edition import ElafAccessEdition


def lift_lite_limits(case_class):
    """Engine tests check every restriction type, whatever the edition: switch the Lite
    limits off for the class (the limit tests leave them on)."""
    patcher = patch.object(ElafAccessEdition, '_elaf_lite_limited', return_value=False)
    patcher.start()
    case_class.addClassCleanup(patcher.stop)


def call_kw(model, name, args, kwargs):
    """What an RPC entry point does on Odoo 15 (/web/dataset/call_kw, call_button, XML-RPC
    and JSON-RPC execute_kw): refuse private names, then ``odoo.api.call_kw`` (looked up at
    call time, as ``odoo.service.model`` does)."""
    check_method_name(name)
    return _api.call_kw(model, name, args, kwargs)


def make_users(env, company):
    """Users shared by the Lite and Pro tests (password = login)."""
    base = 'base.group_user,base.group_partner_manager,base.group_allow_export'
    kw = {'company_id': company.id, 'company_ids': [Command.set(company.ids)]}
    return {
        'clerk': new_test_user(env, login='as_clerk', groups=base, **kw),
        'clerk2': new_test_user(env, login='as_clerk2', groups=base, **kw),
        'admin': new_test_user(env, login='as_admin', groups=base + ',base.group_system', **kw),
        'manager': new_test_user(env, login='as_manager',
                                 groups=base + ',elaf_access_studio_lite.group_access_manager', **kw),
        'viewer': new_test_user(env, login='as_viewer',
                                groups=base + ',elaf_access_studio_lite.group_access_user', **kw),
    }


class AccessCommon(TransactionCase):
    """One company, a few users, and a partner to play with."""

    # The Lite limit tests set this to True.
    elaf_lite_limits = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.elaf_lite_limits:
            lift_lite_limits(cls)
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.company = cls.env.company
        # Start from a clean slate: existing profiles (if any) would count for the Lite limits.
        cls.env['elaf.access.profile'].with_context(active_test=False).search([]).unlink()
        users = make_users(cls.env, cls.company)
        cls.clerk = users['clerk']
        cls.clerk2 = users['clerk2']
        cls.admin_user = users['admin']
        cls.manager = users['manager']
        cls.viewer = users['viewer']
        cls.partner = cls.env['res.partner'].create({'name': 'Access Test Partner'})
        cls.partner_model = cls.env['ir.model']._get('res.partner')

    def _profile(self, name, users=(), lines=(), **vals):
        vals = dict(vals)
        vals.update({
            'name': name,
            'user_ids': [Command.set([u.id for u in users])],
            'model_restriction_ids': [Command.create(dict(line)) for line in lines],
        })
        return self.env['elaf.access.profile'].with_user(self.manager).create(vals)

    def _line(self, **flags):
        vals = {'model_id': self.partner_model.id}
        vals.update(flags)
        return vals

    @contextmanager
    def assertRaisesMsg(self, exception, regex):
        """assertRaises (which rolls back to a savepoint) plus a check of the message."""
        with self.assertRaises(exception) as cm:
            yield cm
        self.assertRegex(str(cm.exception), regex)

    def as_user(self, model, user=None):
        return self.env[model].with_user(user or self.clerk)
