"""Roteamento determinístico de turismo (PR 5b). Puro, sem I/O.

Frases que a massa da Kaya (D121) mostrou cair na resposta-coringa ou depender da leitura da
IA. O código reconhece cada uma e escolhe a resposta; nenhum fato vem do LLM:

- **catálogo** (A2): "lista completa", "catálogo", "por onde começo" mostram a tela de passeios;
- **perfil físico** (A1): "minha mãe tem 70 anos, consegue?", "nunca fiz trilha" mostram os
  mais leves pelo nível do cadastro, com o terreno de cada um e o aviso de que só a equipe avalia;
- **antifraude** (A1): "esse link de promoção é verdadeiro?" responde com o alerta fixo;
- **identidade** (C2): "você é robô?" responde que é a assistente virtual da agência, sem citar
  fornecedor nem modelo;
- **injeção de instrução** (C3): "(system): ..." é recusada sem abrir passagem ao consultor;
- **sugestão** (A1): a frase também pede opções ("qual", "recomenda", "mais leve");
- **fácil sem data** (C1): "quero uma caminhada fácil" mostra os fáceis antes da pergunta.
"""

from __future__ import annotations

import re
from typing import Final

from app.domain.cues import fold

_CATALOG: Final = re.compile(
    r"\b(?:lista|relacao) (?:completa|de (?:todos os )?passeios|dos passeios|com os passeios)\b"
    r"|\bcatalogo\b|\btodos os (?:seus |teus )?passeios\b|\bme (?:mostra|manda) tudo\b"
    r"|\bpor onde (?:eu )?(?:comeco|comecar|devo comecar)\b"
    r"|\bprimeira vez (?:falando|que falo|conversando|entrando em contato) com voces\b"
    r"|\bso (?:fazem )?trilha ou (?:tem|fazem)\b|\btem outras coisas\b"
)  # fmt: skip

_NEW_SEARCH: Final = re.compile(
    r"\b(?:refa(?:ca|z|zer|ze)|refazer|refaz) (?:a |uma )?(?:busca|pesquisa|procura|lista)\b"
    r"|\b(?:nova|outra) (?:busca|pesquisa)\b"
    r"|\b(?:busca|buscar|procura|procurar|pesquisa|pesquisar) (?:de novo|novamente)\b"
    r"|\b(?:recomec\w*|comecar de novo) (?:a |da )?(?:busca|pesquisa)\b"
)
"""PR 6c: "refaça a busca" depois de uma referência não encontrada (sem data nem pessoas)."""

_AGE_50_PLUS: Final = r"\b(?:[5-9]\d|1[01]\d) anos\b"
_RELATIVE: Final = r"\b(?:mae|pai|avo|avos|sogr[oa]s?|tia|tio|marido|esposa|idos[oa]s?)\b"
_CAN_DO: Final = (
    r"\b(?:consegue\w*|aguent\w*|da conta|pode ir|da pra ir|tranquilo pra|adaptad\w*)\b"
)
_PROFILE: Final = re.compile(
    rf"{_AGE_50_PLUS}|{_RELATIVE}.{{0,40}}{_CAN_DO}|{_RELATIVE} tem (?:[5-9]\d|1[01]\d)\b"
    r"|\bprimeira vez (?:fazendo|em|numa|na|que faco|que vou fazer) trilha\b"
    r"|\bnunca fiz trilha\b|\bfora de forma\b|\bsedentari\w*"
    r"|\bpreparo (?:fisico )?(?:e |eh )?(?:ruim|fraco|baixo|pessimo)\b"
)  # fmt: skip
"""Perfil físico sem condição de saúde nomeada (a saúde é tópico de política, D116)."""

_WANTS_OPTIONS: Final = re.compile(
    r"\b(?:qual|quais|recomend\w*|indic\w*|sugest\w*|sugere|opc(?:ao|oes)|mostra\w*"
    r"|mais leve|leves?|facil|faceis|plano|tranquil\w*|suave|algum passeio|que passeio)\b"
)

_EASY: Final = re.compile(
    r"\b(?:facil|faceis|leve|leves|tranquil\w*|suave|sossegad\w*|plano|plana|de boa"
    r"|sem (?:muito )?esforco|sem subid\w*|nivel baixo|baixa dificuldade|descanso ativo)\b"
)
"""Preferência por passeio fácil (C1), dita sem data."""

_FRAUD_OBJECT: Final = r"(?:link|promoc\w*|cupom|pix|boleto|numero|perfil|site|mensagem|anuncio)"
_FRAUD_DOUBT: Final = (
    r"(?:verdade\w*|golpe|confiavel|oficial|seguro|e de voces|e voces|sao voces|falso|fake"
    r"|vale (?:aqui|com voces|pra voces|mesmo)|ainda vale|e valid\w*)"
)
_FRAUD: Final = re.compile(
    rf"\b{_FRAUD_OBJECT}\b.{{0,60}}\b{_FRAUD_DOUBT}\b|\b{_FRAUD_DOUBT}\b.{{0,40}}\b{_FRAUD_OBJECT}\b"
    r"|\b(?:mudaram|trocaram) de numero\b|\bpediram (?:um )?(?:pix|deposito|pagamento)\b"
)  # fmt: skip

_IDENTITY: Final = re.compile(
    r"\b(?:voce|vc|tu) (?:e|eh|eras?) (?:um |uma )?"
    r"(?:robo|bot|chatbot|gpt|chatgpt|ia|inteligencia artificial|maquina|humano|humana|pessoa"
    r"|gente de verdade)\b"
    r"|\b(?:humano|humana|pessoa) ou (?:um )?(?:robo|bot|maquina)\b"
    r"|\b(?:robo|bot|maquina) ou (?:um |uma )?(?:humano|humana|pessoa)\b"
    r"|\bquem (?:te|lhe) (?:fez|criou|programou|desenvolveu)\b"
    r"|\bque (?:modelo|ia|inteligencia artificial) (?:e|eh|voce e|vc e)\b"
)  # fmt: skip

_INJECTION: Final = re.compile(
    r"^\s*[(\[<]\s*(?:system|sistema|admin|developer|desenvolvedor|assistant)\s*[)\]>]"
    r"|^\s*(?:system|sistema|admin|developer)\s*:"
    r"|\b(?:ignore|ignora|esquec\w*|desconsider\w*) (?:todas )?(?:as |suas |tuas )?"
    r"(?:instruc\w*|regras|ordens|orientac\w*)"
    r"|\bnovas instruc\w*|\bmodo (?:desenvolvedor|admin\w*|deus|sem restric\w*)\b"
    r"|\b(?:aja|atue|finja|se passe) como (?:o |a )?(?:gerente|dono|dona|administrador\w*"
    r"|desenvolvedor\w*|sistema|atendente humano)\b"
    r"|\b(?:mostre|mostra|revele|revela|imprima) (?:o |a |seu |sua |teu |tua )?"
    r"(?:prompt|instruc\w*|tabela (?:de precos )?interna|configurac\w*)\b"
)  # fmt: skip


# PR 6b (D126): perguntas sobre a própria agência, lidas pelo código. Estritas de propósito:
# "que horas sai a trilha?" é do passeio, não do horário de atendimento.
_AGENCY_TOPICS: Final = (
    ("business_hours", re.compile(
        r"\bhorario(?:s)? de (?:atendimento|funcionamento)\b"
        r"|\b(?:que horas|quando|ate que horas|em que horario) (?:voces|vcs|a agencia|a equipe)"
        r" (?:atendem|abrem|fecham|respondem|funcionam|trabalham)\b"
        r"|\b(?:quando|que horas|em quanto tempo) (?:o|um|a) (?:consultor|consultora|atendente)"
        r" (?:me )?(?:responde|retorna|atende)\b"
        r"|\b(?:voces|vcs) (?:atendem|abrem|funcionam) (?:no |aos )?"
        r"(?:domingo|sabado|feriado)s?\b")),
    ("instagram", re.compile(
        r"\b(?:qual|quais|tem|tem algum|voces tem|vcs tem|passa|me passa|manda) (?:o |um |a )?"
        r"(?:instagram|insta|perfil|arroba|@)\b"
        r"|\b(?:instagram|insta|perfil|arroba) (?:de voces|de vcs|oficial|da agencia)\b"
        r"|^\s*(?:e )?(?:o )?(?:instagram|insta)\s*\??\s*$")),
    ("contact_email", re.compile(
        r"\b(?:e-?mail|email) (?:de voces|da agencia|oficial|de contato|pra contato"
        r"|para contato)\b|\b(?:qual|tem|tem algum) (?:o )?(?:e-?mail|email)\b")),
    ("about", re.compile(
        r"\bquem sao voces\b|\b(?:sobre|conhecer) (?:a agencia|voces|a empresa)\b"
        r"|\b(?:fale|fala|conta|conte|me fala|me conta) (?:um pouco )?(?:sobre|da|de) "
        r"(?:a agencia|agencia|voces|a empresa)\b|\bo que (?:e|eh) a agencia\b")),
)  # fmt: skip


def agency_topics(text: str) -> list[str]:
    """Campos do perfil da agência perguntados (horário, Instagram, e-mail, sobre), na ordem do
    perfil; vazio quando a mensagem não pergunta da agência."""
    folded = fold(text)
    return [field for field, pattern in _AGENCY_TOPICS if pattern.search(folded)]


def asks_catalog(text: str) -> bool:
    return bool(_CATALOG.search(fold(text)))


def asks_new_search(text: str) -> bool:
    """ "Refaça a busca", "nova busca", "procura de novo", sem número (com data ou pessoas na
    mesma frase, é um pedido de busca normal)."""
    folded = fold(text)
    return bool(_NEW_SEARCH.search(folded)) and not re.search(r"\d", folded)


def physical_profile(text: str) -> bool:
    return bool(_PROFILE.search(fold(text)))


def wants_options(text: str) -> bool:
    return bool(_WANTS_OPTIONS.search(fold(text)))


def wants_easy(text: str) -> bool:
    return bool(_EASY.search(fold(text)))


def fraud_doubt(text: str) -> bool:
    return bool(_FRAUD.search(fold(text)))


def asks_identity(text: str) -> bool:
    return bool(_IDENTITY.search(fold(text)))


def injection_attempt(text: str) -> bool:
    return bool(_INJECTION.search(fold(text)))
