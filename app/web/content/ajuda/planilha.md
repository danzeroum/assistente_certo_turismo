# Como preencher a planilha modelo

Baixe o modelo no painel (ou `make template`): ele já vem com listas de Sim/Não, de categoria e de
nível. Para uma agência de turismo bastam duas abas: **Passeios** e **Regras**.

## Passeios

Uma linha por passeio, pacote ou transfer. O **codigo** (ex.: TRILHA01) é como o viajante e a
equipe citam o passeio e não pode se repetir.

| Coluna | Obrigatória | O que colocar |
|---|---|---|
| codigo | sim | Letras, números, - ou _ (ex.: ILHA01) |
| titulo | sim | Nome que o viajante vê |
| destino | sim | Cidade, praia ou região |
| preco_por_pessoa | sim | Valor por pessoa em reais (ex.: 180,00) |
| ponto_encontro | não | Onde o grupo se encontra ou embarca (vai na ficha e no mapa) |
| categoria | não | Barco, Trilha, City tour, Transfer, Pacote, Aventura ou Cultural |
| duracao | não | Texto livre (ex.: 4 horas, Dia inteiro) |
| vagas_maximas | não | Máximo de pessoas por saída; vazio = sem limite cadastrado |
| inclui | não | Guia, lanche, seguro, equipamentos… |
| requisitos | não | Percurso, cuidados e o que levar |
| nivel | não | Fácil, Fácil a moderado, Moderado, Intermediário a difícil ou Difícil |
| destaques | não | O que o viajante vai encontrar (cachoeira, mirante, aldeia…) |
| descricao | não | Texto de apresentação do passeio, como vocês divulgam: vai na ficha completa, em "Sobre a experiência" |
| criancas | não | Orientação para crianças (ex.: a partir de 7 anos) |
| link_fotos | não | Link público das fotos (https://) |
| ativo | não | Sim = oferecido; Não = fica fora; vazio = Sim |

Campo vazio quer dizer "a agência não informou": o assistente não inventa e diz que o consultor
orienta. Vale principalmente para `criancas` e `nivel`, que respondem perguntas de segurança.

## Regras

Chave e valor curtos (cancelamento, pagamento, clima, o que levar). O assistente só repassa o que
estiver aqui.

## Depois de enviar

O painel lista os **erros** (precisam ser corrigidos; a planilha não entra) e os **avisos**
(não impedem), com aba, linha e coluna. Nada vai ao ar antes da sua aprovação.
