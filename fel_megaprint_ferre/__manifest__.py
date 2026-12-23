# -*- encoding: utf-8 -*-

{
    'name': 'FEL Megaprint',
    'version': '18.0.2.8.10',
    'category': 'Custom',
    'license': 'LGPL-3',
    'description': """ Integración con factura electrónica de Megaprint """,
    'author': 'Rodrigo Fernandez',
    'website': 'http://solucionesprisma.com/',
    'depends': ['fel_gt_ferre', 'point_of_sale'],
    'data': [
        'views/account_view.xml',
        'views/annul.xml',
        'security/pending_credit_group.xml',
        'security/ir.model.access.csv',
        'views/credentials_test_result_views.xml',
        'views/account_journal_views.xml',
        'views/operations.xml',
        'views/retired_credit.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'fel_megaprint_ferre/static/src/prepare.js',
            'fel_megaprint_ferre/static/src/checkout.js',
            'fel_megaprint_ferre/static/src/checkout.xml',
        ],
    },
    'demo': [],
    'installable': True
}
# vim:expandtab:smartindent:tabstop=4:softtabstop=4:shiftwidth=4:


