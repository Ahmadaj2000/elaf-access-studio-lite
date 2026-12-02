from . import models


def uninstall_hook(env):
    """Remove the technical groups of every profile so that nothing restricts after uninstall.

    The groups grant no rights; removing them also removes the memberships, so no orphan
    group is left behind.
    """
    profiles = env['elaf.access.profile'].sudo().with_context(active_test=False).search([])
    groups = profiles.mapped('group_id')
    if groups:
        # group_id is ondelete=restrict: detach the groups before deleting them.
        env.cr.execute("UPDATE elaf_access_profile SET group_id = NULL")
        env['elaf.access.profile'].invalidate_model(['group_id'])
        groups.write({'user_ids': [(5, 0, 0)]})
        groups.unlink()
    env.transaction.invalidate_ormcache('default')
    env.transaction.invalidate_access_cache()
