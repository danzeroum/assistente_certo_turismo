# Assistente Certo Turismo — especificação da vertical de turismo

Derivação independente do `rental-desk-ai` para validar o Assistente Certo com **agências de
turismo e operadoras** (passeios, pacotes, roteiros e transfers). Este documento descreve só o
que muda; todo o resto (segurança, LGPD, canais, painel, fila, auditoria) segue `docs/SPEC.md`.
Decisões: D106 (vertical) e D107 (piloto Kaya Ecoturismo) em `docs/DECISIONS.md`.

## 1. O que continua igual (não negociável)

- Multi-tenant com RLS `ENABLE` + `FORCE` em toda tabela de negócio; papel da aplicação sem
  `BYPASSRLS`.
- Login em 3 passos (senha → TOTP → escolha da agência), RBAC (gestor, consultor = papel
  `corretor` no banco, operador), CSRF, `OUT_OF_SERVICE`, rate limit.
- Janela de 24 h do WhatsApp, só API oficial, templates aprovados, SSE via Redis pub/sub,
  imagens sem EXIF/GPS com expurgo de 90 dias, zero PII em logs e no LLM.
- `audit_log` encadeado por hash em toda resposta enviada.
- **Regra de ouro da IA:** valores, datas, vagas, códigos e fichas vêm só do catálogo e de
  templates Jinja. O LLM extrai a intenção (JSON com esquema) e escreve duas frases curtas, sem
  números, conferidas pelo validador.

## 2. Vocabulário

| Imobiliária (original) | Turismo (esta derivação) | No código (inalterado) |
|---|---|---|
| Imobiliária | Agência de turismo / operadora | `tenant` |
| Corretor | Consultor de turismo | papel `corretor` (`MemberRole`) |
| Imóvel (catálogo) | Passeio, pacote ou roteiro | `property` com `modalities = ['passeio']` |
| Ficha do imóvel | Ficha do passeio | `render.render_tours` / `render_tour_card` |
| Bairro | Destino | `property.neighborhood` |
| Endereço para a visita (`maps_query`) | Ponto de encontro / embarque | `property.meeting_point` |
| Capacidade | Vagas máximas por saída | `property.max_guests` |
| Hóspede / lead | Viajante | `contact` |
| Passagem ao corretor | Passagem ao consultor | `handoff` (fila, Assumir, Desfecho, Devolver à IA) |

## 3. Catálogo: aba `Passeios` da planilha

Uma linha por passeio. Basta a aba `Passeios` (a aba `Imoveis` fica opcional).

| Coluna | Tipo | Obrigatória | Uso |
|---|---|---|---|
| `codigo` | código (A-Z, 0-9, `-`, `_`) | sim | identifica o passeio na conversa ("o ILHA01") |
| `titulo` | texto | sim | nome na ficha |
| `destino` | texto | sim | filtro por cidade/praia/região |
| `ponto_encontro` | texto | não | ficha e link do mapa (`maps_query`) |
| `categoria` | Barco, Trilha, City tour, Transfer, Pacote, Aventura, Cultural | não | filtro ("quero uma trilha") |
| `duracao` | texto livre | não | ficha |
| `preco_por_pessoa` | reais | sim | ficha e total do grupo (centavos no banco) |
| `vagas_maximas` | inteiro ≥ 1 | não | grupo maior não é oferecido |
| `inclui` | texto | não | ficha |
| `requisitos` | texto | não | ficha (idade, nível de esforço, o que levar) |
| `link_fotos` | https | não | ficha |
| `ativo` | Sim/Não | não (vazio = Sim) | "Não" fica fora, com aviso |

A aba `Regras` continua valendo (ex.: cancelamento, pagamento, clima): o assistente repete o
texto aprovado e nunca inventa regra.

## 4. Conversa

1. **Qualificação:** destino ou interesse, tipo de passeio, **data** e **número de pessoas**
   (adultos + crianças). Faltando data ou pessoas, o código pergunta (texto fixo). Data passada
   é perguntada de novo.
2. **Busca** (`app/domain/tours.py`): passeios ativos com preço, no destino e na categoria
   pedidos, com vagas para o grupo. Com valor informado, o total do grupo precisa caber; se
   nada couber, mostra os 3 mais próximos acima, marcados. Ordem: mais barato primeiro (ou o
   mais caro, se pedido).
3. **Ficha (Jinja):** título, código, categoria, destino, duração, ponto de encontro, valor por
   pessoa e total do grupo, inclui, requisitos e sempre:
   *"Sujeito à confirmação de disponibilidade e condições climáticas."* + aviso legal de que a
   reserva só vale após a confirmação do consultor.
4. **Passagem ao consultor** quando o viajante quer reservar/fechar, negociar ou pedir preço de
   grupo, pagar, cancelar, reclamar, pede roteiro personalizado ou uma pessoa. Mesma fila,
   botão Assumir, desfecho e "Devolver para a IA". Silêncio após assumir
   (`human_takeover_minutes`) e `PARAR` (opt-out) como no SPEC.
5. **Fora do escopo** (emprego, receita…): resposta fixa dizendo que atende turismo.

## 5. Prompts

- Extração: `TOUR_EXTRACTION_SYSTEM` (agência só de passeios). Campo novo `tour_category`.
- Redação: `TOUR_WRITER_SYSTEM` — consultor virtual acolhedor, objetivo e honesto; sem números,
  datas, valores, códigos, promessas, clima ou "confirmado/disponível". O validador recusa frase
  que chame passeio de casa, imóvel, quarto ou hospedagem.

## 6. Demonstração

`make seed-demo` (ou `python -m app.cli seed-demo`) cria, além das demos imobiliárias:

- **Agência Demo Litoral & Trilhas** — 8 passeios fictícios (Ilhabela, Ubatuba, Paraty).
- **Kaya Ecoturismo (piloto)** — 7 passeios transcritos dos textos da agência (D107).

As duas ficam ativas, marcadas como demonstração, só com passeios e com o chat do site ligado.
O comando imprime a URL `https://<PUBLIC_BASE_URL>/experimente/<chave>` de cada uma.

## 7. Retomada, passagem e página inicial

- Modelos de retomada pelo app (fora da janela de 24 h): `retomada_atendimento` e
  `retomada_reserva` (substitui `retomada_visita`), com o nome da agência como único parâmetro.
- Passagem para Consultor de passeio: resumo `passeio · destino · N pessoas · data · escolheu
  CÓDIGO` e valor do cartão "R$ X para N pessoas" (total do grupo que a busca mostrou).
- Página inicial pública (`/`) para agências de turismo; o mock repete a ficha de passeio que o
  código monta (conferido em `tests/integration/test_landing.py`).

## 8. Fora do escopo desta etapa

- Controle de vagas por saída e horários de partida (o consultor confirma).
- Pagamento online e emissão de voucher.
- App móvel (`mobile/`): textos e `DemoServer` ainda imobiliários, incluindo o nome antigo
  `retomada_visita` no servidor de demonstração do app (ver PROGRESS).
- Textos de comentários e docstrings internos continuam com o vocabulário imobiliário.
- Templates da Meta com o texto novo: registrar no WhatsApp Manager com os corpos de
  `docs/whatsapp-templates.md` antes do go-live.
