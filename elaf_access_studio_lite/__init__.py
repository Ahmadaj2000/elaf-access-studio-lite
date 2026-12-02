from odoo import SUPERUSER_ID, api

from . import models


def uninstall_hook(cr_or_env, registry=None):
    """Remove the technical groups of every profile so that nothing restricts after uninstall.

    The groups grant no rights; removing them also removes the memberships, so no orphan
    group is left behind.

    Odoo 15 calls the hook with ``(cr, registry)``; tests pass an environment.
    """
    env = cr_or_env if registry is None else api.Environment(cr_or_env, SUPERUSER_ID, {})
    profiles = env['elaf.access.profile'].sudo().with_context(active_test=False).search([])
    groups = profiles.mapped('group_id')
    if groups:
        # group_id is ondelete=restrict: detach the groups before deleting them.
        env.cr.execute("UPDATE elaf_access_profile SET group_id = NULL")
        env['elaf.access.profile'].invalidate_cache(['group_id'])
        groups.write({'users': [(5, 0, 0)]})
        groups.unlink()
    env.registry.clear_caches()
