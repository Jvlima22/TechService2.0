"""Planos de assinatura e seus limites. Fonte única para o webhook da Cakto, a tela de assinatura e a aplicação dos limites."""

PLAN_LIMITS = {
    'starter': {'name': 'Starter', 'users_limit': 2, 'custom_fields_limit': 3},
    'pro': {'name': 'Pro', 'users_limit': 5, 'custom_fields_limit': 99},
    'enterprise': {'name': 'Enterprise', 'users_limit': 999, 'custom_fields_limit': 999},
}


def plan_id(company):
    """Plano vigente. Empresas sem assinatura registrada mantêm o comportamento anterior: demo = Starter, demais = Pro."""
    plan = company.get('plan') or ('starter' if company.get('demo') else 'pro')
    return plan if plan in PLAN_LIMITS else 'pro'


def public_company(company):
    """Dados da empresa que podem ir ao navegador: sem chaves de gateway nem tokens OAuth."""
    safe = {k: v for k, v in company.items() if k != 'payment_settings'}
    return {**safe, 'custom_fields_limit': limits(company)['custom_fields_limit'], 'users_limit': limits(company)['users_limit']}


def limits(company):
    return PLAN_LIMITS[plan_id(company)]
