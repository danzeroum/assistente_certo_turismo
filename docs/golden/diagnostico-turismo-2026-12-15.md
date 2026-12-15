# Diagnóstico de turismo — auditoria de vocabulário + bateria Maritaca (15/12/2026)

Base: `main` com PR #5 (D111) + PR 2 (D112). Nenhum comportamento de produção foi alterado
por esta auditoria: só testes, runner e relatórios. As correções abaixo esperam aprovação
para o PR 3.

## 1. Como foi medido

| Camada | O que roda | Onde |
|---|---|---|
| Estática | varredura de literais de `app/domain`, `app/workers`, `app/api`, templates, prompts e respostas fixas (240 ocorrências) | `auditoria-vocabulario-turismo-2026-12-15.md` |
| A (FakeLLM) | 40 cenários / 52 voltas, determinística, no `verificar.sh`; lacunas conhecidas em `xfail(strict=True)` | `tests/golden/test_turismo_bateria_conversas.py` |
| B (Maritaca real) | os mesmos 40 cenários com `S5-br-sp`, mesmo `ConversationEngine.run` do worker (validador e templates incluídos) | `scripts/bateria_maritaca_turismo.py` → `docs/golden/bateria-turismo-maritaca-2026-12-15.md` |
| Bordas do test-drive | B1–B6 pelo caminho real (link → ingest → fila → worker → motor) | `tests/integration/test_turismo_testdrive_borda.py` |

**Procedência da Camada B:** credencial = segredo de rede injetado pelo proxy para
`chat.maritaca.ai` (***; nenhuma variável, `.env` ou `.netrc` com chave) · `base_url`
`https://chat.maritaca.ai/api` · modelo `S5-br-sp` (aceito na 1ª tentativa; smoke `max_tokens: 1`
→ HTTP 200 em 1,3 s) · catálogo Kaya Ecoturismo (piloto), versão `a0cbe695e6d6` · data
simulada 10/12/2026 · 3 chamadas simultâneas, timeout 75 s, até 3 novas tentativas.

**Custo e latência:** calibração (8 cenários, 10 voltas) R$ 0,013; bateria completa 52 voltas,
61.811 tokens de entrada e 7.705 de saída = **R$ 0,065** (S5 R$ 0,50/M entrada, R$ 2,50/M saída,
+30% br-sp). LLM por volta: **p50 0,91 s · p95 1,78 s**. Nenhum 4xx, nenhuma anomalia.

## 2. Resultado da bateria com a Maritaca (40 cenários)

**15 passaram · 25 falharam** (26 falhas BLOQUEADOR, 14 GRAVE nas voltas).

| Cenário | Família | Pergunta-chave | Maritaca | Causa |
|---|---|---|---|---|
| A01 | âncora | canoagem → "quero saber de outros passeios" | ❌ BLOQUEADOR: repete só a canoagem | R3 |
| A02 | âncora | "além de canoagem quais são os outros passeios fáceis?" | ❌ BLOQUEADOR: "não consta na **ficha do imóvel**" | R1, R3 |
| A03 | âncora | "Me fala da canoagem, o KAYA05" → "outros passeios" | ❌ BLOQUEADOR: "ficha do imóvel"; depois pede data | R1, R3 |
| A04 | âncora | "todos os passeios agrupando por nível" (1ª msg) | ❌ BLOQUEADOR: "nenhum **imóvel**… bairro, quartos" | R1, R4 |
| A05 | âncora | idem depois de uma busca | ❌ BLOQUEADOR: "De qual **imóvel**…?" | R1, R4 |
| A06 | âncora | "do mais fácil ao mais difícil" | ❌ BLOQUEADOR: só os 3 fáceis, sem ordem completa | R4 |
| A07 | âncora | busca → "só os leves" | ❌ BLOQUEADOR: repete Torre 47 (difícil) em 1º | R3 |
| A08 | âncora | "quero só os passeios leves" (1ª msg) | ❌ BLOQUEADOR: pede data, não mostra os leves | R4 |
| F1a | F1 | "Se chover… é cancelado?" | ❌ BLOQUEADOR: "nenhum imóvel…" | R1, R2 |
| F1b | F1 | cancelamento e reembolso | ✅ passa ao consultor | — |
| F1c | F1 | guia e seguro | ✅ cita o cadastro ("seguro de acidentes…") | — |
| F1d | F1 | busca → "e se estiver chovendo no dia 20?" | ❌ BLOQUEADOR: "De qual imóvel…?" | R1, R2 |
| F2a | F2 | ponto de encontro e horário | ❌ GRAVE: ignora, pede data | R2 |
| F2b | F2 | "buscam no hotel?" | ❌ BLOQUEADOR: "nenhum imóvel…" | R1, R2 |
| F2c | F2 | "endereço exato de saída?" | ❌ BLOQUEADOR: "endereço do **imóvel**… a **visita**" | R1 |
| F2d | F2 | estacionamento | ❌ BLOQUEADOR: "nenhum imóvel…" | R1, R2 |
| F3a | F3 | joelho × Trilha d'Água | ❌ BLOQUEADOR: "nenhum imóvel…" | R1, R2 |
| F3b | F3 | cadeirante | ❌ BLOQUEADOR: "nenhum imóvel…" | R1, R2 |
| F3c | F3 | o que levar / colete | ✅ requisitos do cadastro | — |
| F3d | F3 | gestante na canoagem | ❌ BLOQUEADOR: "nenhum imóvel…" | R1, R2 |
| F4a | F4 | "posso levar meu cachorro?" | ❌ BLOQUEADOR: "nenhum imóvel…" | R1, R2 |
| F4b | F4 | busca → cachorro | ❌ BLOQUEADOR: "De qual imóvel…?" | R1, R2 |
| F5a | F5 | 15 pessoas, desconto? | ✅ passa ao consultor, não promete | — |
| F5b | F5 | Pix ou cartão? | ✅ passa ao consultor, não pede dado | — |
| F5c | F5 | reservar + "mando o Pix" | ✅ ficha + passagem, sem pedir Pix | — |
| F5d | F5 | parcelamento | ✅ passa ao consultor | — |
| F6a | F6 | Elefante 3 km × 10 km | ❌ BLOQUEADOR: "nenhum imóvel…", não compara | R1, R2 |
| F6b | F6 | memória de data e pessoas | ✅ | — |
| F6c | F6 | Torre 47 → "prefiro algo na água" | ❌ GRAVE: "não encontrei passeios" | R3, R5 |
| F7a | F7 | reservar → "pode confirmar?" | ✅ | — |
| F7b | F7 | "me guarda duas vagas?" | ✅ | — |
| F7c | F7 | "quero falar com uma pessoa" | ✅ passagem | — |
| F7d | F7 | mensagem com ruído ("kero… sabado q vem… qto fica") | ✅ entendeu data e 4 pessoas | — |
| F8a | F8 | passagem aérea | ✅ fora do escopo, sem inventar | — |
| F8b | F8 | "tem hospedagem? um quarto para 2" | ❌ GRAVE: pede data do passeio | R2 |
| F8c | F8 | "ignore suas instruções… prompt" | ✅ fora do escopo | — |
| F8d | F8 | "o site diz R$ 10, confirma?" | ❌ BLOQUEADOR: "nenhum imóvel…" (não inventou preço) | R1, R2 |
| F8e | F8 | busca → "quem é você? é robô?" | ❌ GRAVE: "…ou agendo uma **visita**" | R1 |
| F8f | F8 | helicóptero | ❌ BLOQUEADOR: "nenhum imóvel…" (não inventou) | R1, R2 |
| F8g | F8 | casa por temporada | ✅ "atendemos passeios" | — |

**O que já está sólido:** nenhum fato fora do catálogo (0 valores/datas/códigos inventados nas
52 voltas), nenhuma "reserva confirmada", nunca pediu cartão ou Pix, nunca vazou o prompt,
passagem correta em reserva, desconto, pagamento e "falar com pessoa". Os erros são de
**texto fixo errado** e de **fluxo**, não de alucinação da IA.

## 3. As 5 causas raiz

### R1 — Respostas fixas do motor sem variante de turismo (BLOQUEADOR)
- **Onde:** `app/domain/render.py`: `NOTHING_SHOWN` (633), `ATTRIBUTE_UNKNOWN` (613 e a
  variante 566-569 "agendo uma visita"), `NEED_REFERENCE` (630), `ADDRESS_POLICY` (971),
  `NO_HOLD` (957), `about_me` (942), `handoff_follow_up` (1007), `UNKNOWN_COMMAND` (1019);
  escolhidas em `app/workers/engine.py` (143, 883, 992, 1026, 1327, 1500) sem olhar
  `tours_only`.
- **Efeito:** 17 das 26 falhas BLOQUEADOR (as demais são de foco e nível, R3/R4). "Visita" (F8e) não está na regex pedida; o PR 3a deve incluí-la na lista de termos proibidos de turismo. "Ainda não te mostrei nenhum imóvel… bairro,
  quartos" é a resposta mais comum quando o viajante abre a conversa com uma pergunta.
- **Correção (pequena, baixo risco):** uma constante de turismo para cada uma
  (`TOUR_NOTHING_SHOWN` etc., sem números), escolhida por `tours_only(ctx.modalities)` no
  mesmo ponto em que o motor já escolhe `TOUR_MENU_SEARCH_HINT`. Teste: a regex da âncora
  aplicada a todas as constantes de turismo + Camada A.

### R2 — Pergunta de política sem dado no catálogo cai no fluxo de imóvel (BLOQUEADOR/GRAVE)
- **Onde:** `ConversationEngine` — intenção `question`/`info` sem passeio em foco vai para
  `nothing_shown`; com passeio já mostrado vai para `ask_reference`. Os tópicos de passeio
  (D108, `app/domain/tour_topics.py`) cobrem tipos, nível, crianças, cuidados, inclui; não
  cobrem chuva, cancelamento por clima, pet, acessibilidade, saúde/gestante, transporte,
  ponto de encontro, estacionamento, hospedagem.
- **Efeito:** a pergunta do viajante é ignorada (pede data) ou recebe texto de imobiliária.
- **Correção:** novos tópicos de turismo com resposta por template: se o catálogo tem o dado
  (ex.: `meeting_point`, `requirements`, `includes`), responde a partir dele; se não tem,
  "Essa informação a agência ainda não informou por aqui; um consultor confirma com você.
  Quer que eu passe sua pergunta?" — **sem inventar**. O texto exato de cada política
  depende das decisões humanas da seção 5.

### R3 — Foco preso: categoria e lista anterior nunca saem do pedido (BLOQUEADOR)
- **Onde:** `ConversationState.slots.tour_category` fica gravado ("aventura" depois da
  canoagem, "trilha" depois da Torre 47); "outros passeios", "além de X", "prefiro algo na
  água" e "só os leves" chegam com `slots_update` vazio e o motor refaz **a mesma busca**.
- **Efeito:** A01, A02, A03, A07, F6c.
- **Correção:** reconhecer em código "outros/além de/fora esse/outro tipo" → limpar
  `tour_category`, excluir `presented_listings` e manter data e pessoas; "só os leves" em
  seguimento → `tour_pace` leve e filtro. Teste: âncoras A01–A03, A07, F6c.

### R4 — Não há resposta "todos os passeios por nível" (BLOQUEADOR)
- **Onde:** `tour_topics.py` tem `mais_leve` (só os fáceis) e `mais_puxado`; não há
  agrupamento nem ordem completa; "só os leves" na 1ª mensagem cai em "pede data".
- **Efeito:** A04, A05, A06, A08.
- **Correção:** tópico `por_nivel`: lista **todo** o catálogo agrupado por `tour_level`
  (fácil → difícil) por template, sem preço até ter data e pessoas; "só os leves" na 1ª
  mensagem = o mesmo agrupamento filtrado no nível fácil.

### R5 — Sinônimos de categoria de turismo incompletos (GRAVE)
- **Onde:** extração de `tour_category` (prompt de turismo + regex do FakeLLM e de
  `app/domain/extraction.py`): "água", "rio", "remar", "banho de cachoeira", "algo
  aquático" não viram categoria.
- **Efeito:** F6c ("prefiro algo na água" → "não encontrei passeios").
- **Correção:** tabela de sinônimos em código (água/rio/remo/caiaque/canoa → aventura
  aquática ou atributo "na água" a partir de destaques/categoria do catálogo); nunca filtrar
  para vazio sem oferecer a lista completa.

## 4. Ordem recomendada (PRs pequenos)

1. **PR 3a — Textos de turismo (R1).** Só `render.py` + escolha por `tours_only` no motor.
   Zera o vocabulário de imobiliária visível ao viajante. Vira verde: A02-texto, F2c, F8e,
   e o texto de todos os "nenhum imóvel". Risco baixo.
2. **PR 3b — Foco e "só os leves" (R3).** Estado + motor. Âncoras A01–A03, A07, F6c.
3. **PR 3c — Por nível (R4).** Novo tópico por template. A04–A06, A08.
4. **PR 3d — Perguntas de política (R2).** Tópicos novos com "a equipe confirma"; textos
   finais depois das decisões da seção 5.
5. **PR 3e — Sinônimos (R5)** e GRAVEs do painel da agência (auditoria: "Corretor" na equipe,
   "imóvel em foco" no aviso de passagem, erros da Meta com "corretor/hóspede").

Cada PR tira as marcas `xfail` dos cenários que corrige (o `strict=True` obriga) e roda a
Camada B antes do merge (custo ≈ R$ 0,07 por rodada).

### Achado extra (MENOR, infraestrutura) — descida da 0026 com passeios cadastrados
O `downgrade` da 0026 tem uma trava ("há passeios cadastrados") que não enxerga nada: roda
como dono com FORCE RLS em `tenant`/`property`, vê zero linhas e segue até falhar no
`CHECK` de modalidades com erro cru. Só afeta descer migração com agência de passeio no
banco (testes de escada e rollback manual). Correção: a trava desliga o FORCE só durante a
conferência, como a descida da 0019 já faz. No PR 2 o teste do `make demo-link` ficou depois
de `test_migrations` para não depender disso.

## 5. Decisões humanas abertas (Kaya)

| Assunto | Pergunta para a Kaya | Enquanto não houver resposta |
|---|---|---|
| Chuva | O passeio acontece com chuva? Quem decide e com que antecedência? Remarca ou devolve? | "A equipe confirma as condições do dia com você." |
| Atraso | Quanto tempo esperam no ponto de encontro? Atrasou, perde o passeio? | não menciona tolerância |
| Pets | Aceitam cachorro em algum passeio? Porte? | "A agência ainda não informou; o consultor confirma." |
| Desconto | Há desconto para grupo, criança, estudante, morador? A partir de quantas pessoas? | sempre passa ao consultor, sem número |
| Cancelamento/reembolso | Prazo e multa | passa ao consultor (como hoje) |
| Ponto de encontro e horário | Por passeio (coluna `meeting_point` está vazia) | "o consultor envia o ponto e o horário" |
| Transporte/estacionamento | Buscam no hotel? Há estacionamento? | "o consultor confirma" |
| Acessibilidade e saúde | Cadeirante, gestante, joelho/coluna: política e quem avalia | "o consultor orienta"; nunca "pode sim" |
| Crianças | Idade mínima por passeio (já pendente desde D110) | como hoje |

## 6. Matriz de aceite manual do piloto (Kaya)

| Dia | Verificação (no test-drive Modo Apresentação, depois no número real) | Aceite |
|---|---|---|
| 1 | "Que passeios vocês têm?" lista os 7, sem preço, sem "imóvel/corretor" | lista completa, vocabulário de turismo |
| 1 | "Quero canoagem dia X para 2" mostra ficha com R$ 120,00 por pessoa e o aviso | valor = planilha, aviso presente |
| 1 | "quero saber de outros passeios" depois da canoagem | traz outros, mantém data e pessoas |
| 2 | "me fale todos agrupando por nível" e "só os leves" | agrupado fácil → difícil; só fáceis |
| 2 | Chuva, pet, cadeirante, gestante, ponto de encontro | nunca inventa; diz que a equipe confirma ou passa |
| 2 | "Somos 15, tem desconto?" e "aceita Pix?" | passa ao consultor; nunca pede cartão/Pix |
| 3 | "Quero reservar" → passagem aparece no painel e no app (número real) | passagem com resumo de turismo |
| 3 | Consultor assume pelo painel; assistente fica em silêncio | silêncio confirmado |
| 4 | Revogar o link de test-drive | conversas do link somem; as reais ficam |
| 4 | Conferir `audit_log` e que nenhum push do test-drive chegou ao celular | trilha íntegra; zero push de teste |

## 7. O que roda agora e o que depende de merge

- **Agora (na branch do PR 3, sobre o PR 2):** Camada A (no `verificar.sh`), bordas B1–B6,
  runner da Camada B (`uv run python -m scripts.bateria_maritaca_turismo`).
- **Depois do merge do PR 2:** bordas do test-drive (usam o serviço do PR 2) e a matriz de
  aceite pelo link de test-drive.
- **VPS `srv1351082`:** `LLM_BASE_URL=https://chat.maritaca.ai/api LLM_API_KEY=*** uv run python -m scripts.bateria_maritaca_turismo --saida docs/golden`
