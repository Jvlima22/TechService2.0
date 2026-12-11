TEMPLATES = [
    {'id':'assistance','name':'Assistência técnica','item_label':'Equipamento','icon':'Laptop','fields':[{'id':'brand','name':'Marca','type':'text'},{'id':'model','name':'Modelo','type':'text'},{'id':'serial','name':'Número de série','type':'text'},{'id':'accessories','name':'Acessórios recebidos','type':'text'}],
     'texts':{'item_placeholder':'Ex.: iPhone 13 Pro, 128 GB'}},
    {'id':'automotive','name':'Oficina automotiva','item_label':'Veículo','icon':'Car','fields':[{'id':'plate','name':'Placa','type':'text'},{'id':'model','name':'Modelo / ano','type':'text'},{'id':'mileage','name':'Quilometragem','type':'number'},{'id':'fuel','name':'Combustível','type':'select','options':['Flex','Gasolina','Diesel','Elétrico']}],
     'texts':{'item_placeholder':'Ex.: Fiat Argo 1.3 2021, prata','problem_placeholder':'Relato do cliente e condição do veículo na entrada','item_column':'VEÍCULO / SERVIÇO'}},
    # Prestadores de serviços gerais e manutenção (marido de aluguel, reparos, instalações).
    # As opções antigas do tipo (Preventiva, Corretiva, Instalação) continuam válidas para OS já criadas.
    {'id':'maintenance','name':'Manutenção e serviços gerais','item_label':'Serviço solicitado','icon':'Wrench','fields':[{'id':'address','name':'Endereço do serviço','type':'text'},{'id':'area','name':'Cômodo / local','type':'text'},{'id':'type','name':'Tipo de serviço','type':'select','options':['Elétrica','Hidráulica','Pintura','Montagem de móveis','Instalação','Pequenos reparos','Alvenaria','Preventiva','Corretiva','Outros']}],
     'texts':{'item_placeholder':'Ex.: Instalação de chuveiro e troca de 3 tomadas','problem_label':'Descrição do serviço','problem_placeholder':'O que precisa ser feito, onde fica e observações de acesso ao local','due_label':'Data agendada','diagnosis_title':'Avaliação e orçamento','diagnosis_label':'Avaliação no local','diagnosis_placeholder':'O que foi verificado e o que será feito','diagnosis_empty':'Avaliação ainda não registrada.','start_diagnosis':'Iniciar avaliação','deliver_action':'Finalizar OS','item_column':'SERVIÇO','entry_column':'Entrada / Avaliação','status_labels':{'diagnosis':'Em avaliação','completed':'Concluída','delivered':'Finalizada'}}},
    {'id':'beauty','name':'Estética e bem-estar','item_label':'Procedimento','icon':'Sparkles','fields':[{'id':'area','name':'Área de tratamento','type':'text'},{'id':'sessions','name':'Número de sessões','type':'number'},{'id':'restrictions','name':'Restrições / alergias','type':'text'}],
     'texts':{'item_placeholder':'Ex.: Limpeza de pele profunda','problem_label':'Objetivo do atendimento','problem_placeholder':'O que a cliente deseja tratar e observações','due_label':'Data agendada','diagnosis_title':'Avaliação e orçamento','diagnosis_label':'Avaliação','diagnosis_placeholder':'Avaliação e procedimento indicado','diagnosis_empty':'Avaliação ainda não registrada.','start_diagnosis':'Iniciar avaliação','item_column':'PROCEDIMENTO','entry_column':'Entrada / Avaliação','status_labels':{'diagnosis':'Em avaliação'}}},
]
STATUSES = {'open':'Aberta','diagnosis':'Em diagnóstico','awaiting':'Aguardando aprovação','awaiting_payment':'Aguardando pagamento','approved':'Aprovada','rejected':'Recusada','paid':'Paga','in_progress':'Em execução','completed':'Pronto','delivered':'Entregue','cancelled':'Cancelada'}
TRANSITIONS = {'open':['diagnosis','cancelled'],'diagnosis':['awaiting','cancelled'],'awaiting':['diagnosis','awaiting_payment','cancelled'],'awaiting_payment':['paid','cancelled'],'approved':['in_progress','cancelled'],'rejected':['diagnosis','cancelled'],'paid':['in_progress','cancelled'],'in_progress':['completed','cancelled'],'completed':['delivered','cancelled'],'delivered':[],'cancelled':[]}

def template(niche): return next(t for t in TEMPLATES if t['id'] == niche)

def status_label(niche, status):
    """Nome do status no vocabulário do nicho (ex.: 'Em avaliação' em serviços gerais)."""
    labels = next((t.get('texts', {}).get('status_labels', {}) for t in TEMPLATES if t['id'] == niche), {})
    return labels.get(status) or STATUSES.get(status, status)

def validate_fields(values, fields):
    from fastapi import HTTPException
    from datetime import date
    allowed = {f['id']:f for f in fields}
    for key, value in values.items():
        if key not in allowed: raise HTTPException(422, 'Campo não permitido pelo template')
        f = allowed[key]
        if value in ('', None): continue
        try:
            if f['type'] == 'number':
                import math
                if not math.isfinite(float(value)): raise ValueError()
            elif f['type'] == 'date': date.fromisoformat(str(value))
            elif f['type'] == 'select':
                if value not in f.get('options', []): raise ValueError()
            elif not isinstance(value, str) or len(value) > 2000: raise ValueError()
        except (ValueError, TypeError): raise HTTPException(422, f"Valor inválido em {f['name']}")