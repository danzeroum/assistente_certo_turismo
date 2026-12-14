# Assistente Certo Turismo

Consultor Virtual de Turismo com IA no WhatsApp e no chat do site para agências de turismo
(passeios, pacotes, roteiros e transfers). Derivado do `rental-desk-ai` (Assistente Certo para
imobiliárias): a infraestrutura e a segurança são as mesmas; o domínio foi adaptado.

- Adaptação para turismo (catálogo, fluxo, fichas, demos): [`docs/TURISMO_SPEC.md`](docs/TURISMO_SPEC.md) · D106 e D107 em `docs/DECISIONS.md`

- Fonte da verdade do produto: [`docs/SPEC.md`](docs/SPEC.md)
- Regras do projeto: [`CLAUDE.md`](CLAUDE.md)
- Andamento: [`docs/PROGRESS.md`](docs/PROGRESS.md) · Decisões: [`docs/DECISIONS.md`](docs/DECISIONS.md)
- Para agentes de código (mapa, onde mexer, como testar): [`AGENTS.md`](AGENTS.md) → [`docs/agentes/`](docs/agentes/)

## Testar no seu computador (recomendado)

```bash
bash scripts/teste-local.sh   # sobe tudo, cria operador, demonstração e link do kit
```

Guia completo, com o roteiro do que testar em cada tela: [`docs/teste-local.md`](docs/teste-local.md).
Com o WhatsApp de verdade (número de teste da Meta, sem parceiro): [`docs/numero-teste-meta.md`](docs/numero-teste-meta.md).

## Demonstração de turismo

```bash
make up && make migrate
make seed-demo   # cria "Agência Demo Litoral & Trilhas" e "Kaya Ecoturismo (piloto)"
```

O `seed-demo` imprime, para cada agência, a URL do chat de demonstração
(`https://localhost/experimente/<chave>`). O painel fica em `https://localhost/painel`
(login do operador: senha → TOTP → escolha da agência). A planilha das agências tem a aba
**Passeios** (código, título, destino, ponto de encontro, categoria, duração, preço por pessoa,
vagas, inclui, requisitos, ativo).

## Começo rápido (desenvolvimento)

Requisitos: Docker com Compose v2, `make`, e [uv](https://docs.astral.sh/uv/) para rodar testes fora do Docker.

```bash
make up        # gera .env com segredos aleatórios (se não existir) e sobe tudo
make migrate   # aplica as migrações
curl -k https://localhost/health
```

Testes e qualidade:

```bash
make dev           # instala dependências locais (uv)
make test-deps-up  # Postgres e Redis de teste em portas locais
make lint test
```

## Produção

Numa VPS Ubuntu LTS limpa: `sudo ./deploy/install.sh` (veja `docs/runbook.md`).
