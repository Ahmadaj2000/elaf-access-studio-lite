{
    'name': 'Access Studio Lite',
    'version': '15.0.1.0.0',
    'category': 'Administration',
    'summary': 'Access profiles enforced on the server: deny read, create, modify, delete and '
               'export per model, hide menus. Lite: 1 profile, 3 users, 5 models, one company.',
    'description': """
Access Studio Lite
==================
Access profiles whose restrictions are enforced by the server, not only hidden in the
user interface. A restriction applies to every path: buttons, keyboard shortcuts,
JSON-RPC calls from the web client, the external API and imports.

* Access profiles: a profile owns a technical group; assigning a user to a profile adds
  the user to that group. Restrictions of several profiles add up (deny wins).
* Per model: deny read, create, modify or delete; deny export.
* Hide menus (and their sub-menus) for the members of a profile.
* Clear, translated error messages naming the profile that denies the operation.
* Restriction summary per profile, change history in the profile chatter, dashboard,
  English and Arabic.
* Superuser and administrators (Settings group) are never restricted.

Lite edition limits (fully disclosed)
-------------------------------------
* One company: every profile applies to the same single company.
* 1 active profile.
* Up to 3 users.
* Up to 5 restricted models.
* Read-only users, disabling developer mode, and denying import, archive or duplicate
  are part of the Pro edition.
* When a limit is reached, existing profiles keep enforcing their restrictions and can
  always be edited, emptied, archived or deleted.

A Pro edition is available.
""",
    'author': 'Elaf Development',
    'website': 'https://www.elaf-development.com/',
    'support': 'info@elaf-development.com',
    'license': 'LGPL-3',
    'depends': ['base', 'web', 'mail'],
    'data': [
        'security/access_security.xml',
        'security/ir.model.access.csv',
        'views/access_profile_views.xml',
        'views/access_client_actions.xml',
        'views/access_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'elaf_access_studio_lite/static/src/scss/elaf_tokens.scss',
            'elaf_access_studio_lite/static/src/dashboard/*.js',
            'elaf_access_studio_lite/static/src/comparison/*.js',
        ],
        # Odoo 15: OWL templates are served by the web.assets_qweb bundle.
        'web.assets_qweb': [
            'elaf_access_studio_lite/static/src/dashboard/*.xml',
            'elaf_access_studio_lite/static/src/comparison/*.xml',
        ],
    },
    'images': ['static/description/banner.png', 'static/description/main_screenshot.png'],
    'uninstall_hook': 'uninstall_hook',
    'application': True,
    'installable': True,
}
