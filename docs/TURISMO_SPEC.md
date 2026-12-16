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
| `requisitos` | texto | não | ficha e "cuidados" (percurso, o que levar) |
| `nivel` | Fácil, Fácil a moderado, Moderado, Intermediário a difícil, Difícil | não | ficha, "qual o mais leve" e recomendação por perfil (D108) |
| `destaques` | texto (até 300) | não | ficha e "o que vou encontrar" (D108) |
| `descricao` | texto (até 1500) | não | ficha completa, "Sobre a experiência" (D125); fica em `properties.public_notes`, sem migração |
| `criancas` | texto (até 200) | não | ficha e "pode levar criança?" (D108); vazio = o consultor orienta |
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
3. **Cards e ficha (Jinja, D125):** na lista da busca, card enxuto (nome, categoria, destino,
   nível com ícone, duração, valor por pessoa e total do grupo), sem o código. A ficha completa
   (pelo número da opção) traz "Sobre a experiência" (coluna `descricao`; sem ela, os
   destaques), o bloco com ícones (📊 Nível, 📏 Percurso, ⏳ Duração, 💰 Valor, ✅ Incluso,
   📍 Ponto de encontro), crianças, `📸 *Ver fotos do passeio:* <link>` (coluna `link_fotos`, só
   `https://`; sem link, a linha some) e `Ref.: <código>` no rodapé. O link de fotos nunca entra
   nas listas (D126). Toda mensagem com valores
   ou ficha leva uma única nota em itálico: *"Valores referência do cadastro; nossa equipe valida
   vaga e condições do tempo antes de fechar o passeio."*
4. **Passagem ao consultor** quando o viajante quer reservar/fechar, negociar ou pedir preço de
   grupo, pagar, cancelar, reclamar, pede roteiro personalizado ou uma pessoa. Mesma fila,
   botão Assumir, desfecho e "Devolver para a IA". Silêncio após assumir
   (`human_takeover_minutes`) e `PARAR` (opt-out) como no SPEC.
5. **Fora do escopo** (emprego, receita…): resposta fixa dizendo que atende turismo.
6. **Dados da agência (D126):** horário de atendimento, Instagram, e-mail e "quem são vocês" vêm
   do Perfil da agência (Painel → Configurações → Perfil; os três canais aparecem só para
   agência de passeios). O horário vem com "Fora desse horário, sua mensagem fica registrada e a
   equipe responde assim que voltar." (nada de resposta imediata). O que não estiver cadastrado,
   a equipe passa. O alerta de promoção/golpe cita o Instagram oficial quando cadastrado.

### 4.1 Perguntas sobre os passeios (D108)

Antes de dar data e pessoas, o viajante costuma perguntar sobre os passeios. O código detecta o
assunto (`app/domain/tour_topics.py`, regex sobre o texto sem acento) e responde por template,
**só com o que a agência cadastrou**, sem preço (valores só na ficha, com data e pessoas):

| Assunto | Exemplos | Resposta |
|---|---|---|
| `tipos` | "que tipo de passeio vocês têm?" | lista: título, código, categoria, nível, duração |
| `mais_leve` | "qual o mais leve?", "minha mãe aguenta?" | passeios de menor `nivel`, com `requisitos` |
| `criancas` | "dá pra levar criança?" | coluna `criancas`; vazia = "a agência ainda não informou", o consultor confirma |
| `cuidados` | "é perigoso?", "o que levar?", "precisa saber nadar?" | `nivel` + `requisitos` + aviso de tempo |
| `destaques` | "o que vou encontrar?", "como é a aldeia?" | `destaques` (ou `inclui`) |
| `recomendacao` | "qual você recomenda?" | grupos por perfil: com calma, mais preparo, cultura, na água |

- O passeio em foco vem do código citado, do nome ("a canoagem", "Torre 47") ou de "esse"
  depois de uma resposta. "Quero reservar a canoagem" passa ao consultor com o passeio marcado.
- Pedidos de pessoa, desconto, pagamento, reclamação e roteiro personalizado continuam indo ao
  consultor, mesmo falando de criança ou de um passeio.
- O número de pessoas dito junto é guardado; data dita junto vira busca normal.
- Conjunto de ouro: `tests/golden/cases/turismo.yaml` (`catalog: kaya | litoral`).

### 4.2 Perfil na busca (D109)

"Mais leve", "vai criança", "minha mãe é idosa" ou "queremos desafio" ficam no estado
(`tour_pace`). Com data e pessoas, a busca mostra primeiro os passeios de nível compatível
(depois os moderados ou sem nível, por fim os opostos), cada grupo por preço, e a resposta diz
"Pelo que você contou, mostro primeiro os passeios de nível mais fácil". Nada é escondido.

### 4.3 Grupo fechado e lista de interesse (D109)

| Pedido | Exemplos | O que o assistente anota | Motivo da passagem |
|---|---|---|---|
| Grupo fechado | "sou de uma agência", "grupo da escola, 40 alunos", "excursão" | nome da agência ou do grupo, passeio, data, pessoas | `grupo_fechado` |
| Lista de interesse | "vou sozinha, tem grupo?", "lista de interesse", "formar grupo" | passeio ou "qualquer um", data ou "flexível", pessoas | `lista_interesse` |

- Sem cotação: valores e condições de grupo são do consultor.
- O nome do grupo não vai à IA. Pedido de atendente no meio passa com o que já foi anotado.
- No Telegram e no chat do site, a passagem pede um telefone de retorno (D083).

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
`make sync-kaya` leva à conta da Kaya que já existe o catálogo revisado (descrições e os 7 links
do catálogo oficial do WhatsApp) e o perfil (horário, Instagram, e-mail, apresentação), sem
apagar conversas nem mexer em outras agências.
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
