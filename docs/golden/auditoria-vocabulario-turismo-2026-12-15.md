# Auditoria de vocabulário imobiliário — turismo (15/12/2026)

Varredura estática de `app/domain/`, `app/workers/`, `app/api/`, `app/web/templates/`, prompts
e respostas fixas: literais de texto do código (sem docstrings) e texto visível dos templates,
procurando `ficha do imóvel`, `imóvel`, `corretor`, `inquilino`, `locação`, `temporada`,
`quartos`, `suítes`, `contrato`, `fiador`, `IPTU`, `condomínio`. 240 ocorrências; abaixo, as que
importam, classificadas pelo que **uma agência só de passeios** (Kaya) pode realmente mostrar.

Severidade: **BLOQUEADOR** = o viajante vê (confirmado pela bateria com a Maritaca, ou caminho
alcançável sem guarda de turismo); **GRAVE** = a equipe da agência vê no painel/avisos, ou o
viajante vê num caminho menos comum; **MENOR** = interno, só no ramo de imobiliária (inalcançável
para agência só de passeios), nome técnico ou falso positivo.

## Viajante (respostas do assistente)

| arquivo | função/trecho | texto exibido | severidade/risco |
|---|---|---|---|
| `app/domain/render.py:633` | `NOTHING_SHOWN` (motor: `"nothing_shown"`) | "Ainda não te mostrei nenhum **imóvel** nesta conversa. Me conte o que procura (tipo, **bairro, quartos**, valor ou datas)…" | **BLOQUEADOR** — resposta mais frequente da bateria real: 1ª mensagem com pergunta (chuva, pet, cadeirante, joelho, gestante, estacionamento, hotel, helicóptero, "agrupar por nível", preço do "site") |
| `app/domain/render.py:613` | `ATTRIBUTE_UNKNOWN` | "Essa informação não consta na **ficha do imóvel**…" | **BLOQUEADOR** — "Me fala do KAYA05", "outros passeios fáceis" (Maritaca) |
| `app/domain/render.py:630` | `NEED_REFERENCE` (`Action.ASK_REFERENCE`) | "De qual **imóvel** você está falando?…" | **BLOQUEADOR** — depois de uma busca: "agrupar por nível", "e se chover no dia 20?", "posso levar meu cachorro?" |
| `app/domain/render.py:971` | `ADDRESS_POLICY` (`asks_exact_address`) | "O endereço completo do **imóvel**… a **visita** é marcada com um consultor…" | **BLOQUEADOR** — "qual o endereço exato de saída?" |
| `app/domain/render.py:566-569` | `ATTRIBUTE_UNKNOWN` (variante com equipe) / `_BACK_TO_SEARCH` | "…sigo com a busca ou **agendo uma visita**." | **BLOQUEADOR** — "quem é você? é robô?" depois de uma busca (Maritaca); visita é do fluxo de imóvel |
| `app/domain/render.py:957` | `NO_HOLD` (`Cue.HOLD`) | "Não consigo segurar nem bloquear um **imóvel** pelo chat…" | **BLOQUEADOR** (estático) — "me guarda as vagas?" com intenção de conversa; sem guarda de turismo |
| `app/domain/render.py:942` | `about_me` (`Cue.ABOUT_ME`) | "…Busco **imóveis** no cadastro da agência… **Visitas**…" | **BLOQUEADOR** (estático) — "quem é você?" na 1ª mensagem com intenção humana |
| `app/domain/render.py:1007` | `handoff_follow_up` | "…posso tirar dúvidas sobre os **imóveis**." | **BLOQUEADOR** (estático) — mensagem seguinte a uma passagem |
| `app/domain/render.py:1019` | `UNKNOWN_COMMAND` | "…(tipo de **imóvel**, **bairro**, datas ou valor)…" | **GRAVE** — comando `/algo` diferente de `/start` (Telegram/webchat) |
| `app/domain/render.py:892` | `_capacity_answer` | "A lotação vem do cadastro do **imóvel**…" | **GRAVE** — pergunta de lotação com passeio em foco |
| `app/domain/render.py:1099-1107` | `filters_echo` | "…**imóveis**… **quartos**" | **GRAVE** — eco de filtros editados ("sem…", "tira…") |
| `app/domain/render.py:358-363` | `filter_notes` | "Não consta na ficha destes **imóveis**…" | **GRAVE** — filtro de atributo sem dado |
| `app/domain/season.py:98` | `stay_limits` | "…e um **corretor** confirma as condições." | MENOR — só com tarifas por noite (vazio no catálogo de passeios) |
| `app/domain/season.py:69` / `render.py:1040` | `coverage` / `no_rates_for_dates` | "…as tarifas de **temporada** vão de…" | MENOR — idem |
| `app/domain/render.py:300-337, 430-479, 526, 716, 758-783, 863` | busca de imóvel/venda/locação, `_fees`, `kind_term`, `wrong_kind` | "**imóvel**", "**quartos**", "**suítes**", "**condomínio**", "**IPTU**", "**fiador**" | MENOR — ramo de imobiliária; para agência só de passeios o motor responde `unsupported_modality` antes |
| `app/domain/render.py:307,317` | `unsupported_modality` | "No momento não temos opções de aluguel por **temporada**… atendemos passeios" | MENOR (aceitável) — repete o termo que o viajante usou |

## Equipe da agência (painel, avisos, e-mail)

| arquivo | função/trecho | texto exibido | severidade/risco |
|---|---|---|---|
| `app/domain/notices.py:187` | `_context_parts` (resumo da passagem) | "**imóvel** em foco" | **GRAVE** — aviso de passagem à equipe |
| `app/domain/notices.py:157` | `summary_text` | "+ **quartos**" | MENOR — só com pedido de imóvel |
| `app/domain/meta_errors.py:28,36` | erros da Meta no painel | "responda pelo WhatsApp do **corretor** ou espere o **hóspede**…" | **GRAVE** — painel da agência |
| `app/workers/conversation_desk.py:578` | `send_card` | rótulo "**Imóvel**" | **GRAVE** — painel (enviar ficha) |
| `app/web/templates/panel/team.html:15-18` | papel do membro | "**Corretor**", "Editar plantão…" | **GRAVE** — equipe da agência |
| `app/workers/team.py:35` / `app/api/app/gestao.py:142` | `clean_invite` / `InviteIn` | "Escolha gestor ou **corretor**." | **GRAVE** — erro no convite (painel/app) |
| `app/domain/para_resolver.py:68` | `Pendencias` | "**corretor**" | GRAVE — início do painel |
| `app/web/templates/panel/settings.html:56` | ajuda das modalidades | "…comprar, alugar por ano ou por **temporada**…" | GRAVE — ajuda das configurações |
| `app/web/templates/panel/_conversa.html:146-148` | campo "property_code", rota `/imoveis` | (atributos, não texto) | MENOR — interno |
| `app/web/templates/panel/agenda.html`, `_datas_cab.html`, `_conversa_recusa.html` | comentários Jinja | (não exibido) | MENOR — comentário |
| `app/domain/calendar_sync.py:78-82` | `visit_event` | "**Imóvel**: …" | MENOR — agenda de visitas (imóvel) |
| `app/domain/tenant_admin.py:65` | `clean_modalities` | "marque ao menos uma modalidade (**temporada**, **locação anual** ou venda)" | MENOR — operador; lista sem "passeio" |

## Interno, contrato ou falso positivo

| arquivo | função/trecho | texto exibido | severidade/risco |
|---|---|---|---|
| `app/api/app/catalogo.py:78-175` | rotas `/imoveis…` | caminho da API do app | MENOR — contrato do app (`mobile/` fora do escopo) |
| `app/domain/modality.py`, `handoff_card.py`, `notices.py:28,138`, `search.py`, `filters.py`, `extraction.py`, `cues.py`, `holidays.py`, `tour_*.py` | enums, nomes de modelo da Meta, regex de entrada | "temporada", "locacao_anual", "passagem_corretor"… | MENOR — identificadores e reconhecimento do que o viajante escreve |
| `app/domain/prompts.py:74,234,278,284` | `EXTRACTION_SYSTEM`/`WRITER_SYSTEM` | "imobiliária…" | MENOR — prompts de imobiliária; agência só de passeios usa `TOUR_*_SYSTEM` |
| `app/domain/simulation.py` | cenários e rótulos do simulador | "casa de 4 quartos", "IPTU", "Quartos (mín.)" | MENOR — `scenarios_for` filtra por modalidade; resumo de passeio corrigido no PR 1 |
| `app/adapters/fake_llm.py` | dublê de teste | "quartos", "corretor"… | não se aplica |
| `app/workers/agenda.py`, `handoffs.py`, `visits.py` (5 em logs) | nomes de evento de log | "recusa_do_corretor"… | MENOR — log interno, sem dado pessoal |
| `app/web/templates/landing.html:3,80` | "alta **temporada**" | turismo | falso positivo |
| `app/web/templates/public/fluxo.html` (50) | página técnica `/fluxo` | todo o fluxo de imobiliária | MENOR — link oculto na fase 2.4; a rota ainda responde |
| `app/web/templates/demo/*`, `app/workers/sales_demo_chat.py` | kit de vendas antigo | "corretor", "hóspede" | resolvido no PR 2 (test-drive) |

## Leitura

- Raiz comum dos BLOQUEADORES: as **respostas fixas de reserva do motor** (`render.py`) não têm
  variante de passeio, e o motor só escolhe o texto de turismo em poucos pontos
  (`TOUR_MENU_SEARCH_HINT`, fichas, tópicos D108). Correção pontual e de baixo risco: uma
  variante de turismo para cada uma dessas 8 constantes, escolhida por `tours_only`.
- A segunda raiz é de fluxo, não de texto: perguntas de política sem dado no catálogo (chuva,
  pet, acessibilidade, saúde, transporte) caem em `nothing_shown`/`ask_reference` em vez de
  "isso a agência ainda não informou; a equipe confirma" — ver a bateria.
