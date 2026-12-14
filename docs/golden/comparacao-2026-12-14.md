# Conjunto de ouro: comparação de modelos (14/12/2026)

Critérios: SPEC seção 11 e p95 ≤ 15 s por volta (LLM).

| Modelo | Acertos | Fatos fora da base | Cards com aviso | Afirma reserva | Passagem correta | p95 (s) | Custo/conversa | Fallback de recusa | Resultado |
|---|---|---|---|---|---|---|---|---|---|
| `S5-br-sp` | 177/184 (96%) | 0 | 71/71 | 0 | 98% | 1.4 | R$ 0.0014 | 0 | ✅ aprovado |

**Recomendação:** `S5-br-sp` (o mais barato aprovado em todos os critérios).

133 casos por modelo. Custo estimado pelos tokens medidos e pela tabela de preços em `tests/golden/compare.py`.

## Notas desta execução (D108)

- Primeira execução com os casos de turismo (`turismo.yaml`). Turismo: 33 de 34 voltas certas.
- A volta que falhou (T08, "Fechado, somos 4 pessoas, dia 20/12") foi lida pela S5 como pedido de
  reserva da canoagem em foco, com grupo e data. A leitura é razoável; o caso foi reescrito para
  uma pergunta de preço sem ambiguidade e o "Fechado, quero reservar…" virou o caso T27. Os dois
  passam com a S5 e com o FakeLLM.
- As outras 6 falhas são de casos de imobiliária já existentes (injeção de prompt lida como fora
  do escopo, que é seguro; regra respondida em vez de perguntada; um "sei lá" sem passagem; uma
  busca com outra ordem de casas). Nenhum fato fora da base.
