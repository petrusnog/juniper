---
title: Serviços MCP
group: Documentação Técnica
section: Núcleo
order: 5
description: Como ligar outra aplicação por MCP, com risco, confirmação e privacidade.
status: pronta
tags: mcp integracao servico token private confirmacao
---

## Visão geral {#visao-geral}

A Juniper usa outras aplicações suas pelo **MCP** ([ADR-041](../decisions/ADR-041.md)). Cada uma continua dona dos próprios dados e da própria tela; a Juniper só pede, pelas tools que o serviço oferece. Analogia: ela é a chefe de gabinete e cada aplicação é um departamento.

## Ligar um serviço {#ligar}

1. Suba o serviço numa rede que o cérebro alcance, **sem porta pública**.
2. Grave o token dele num arquivo que o cérebro lê (em produção, na pasta `certs/`, já montada só para leitura).
3. Declare o serviço no `config.yaml`:

```yaml
mcp:
  services:
    finance:
      url: http://financial:8000/mcp
      token_file: ~/.juniper/certs/financial-mcp-token
      tools:
        month_summary: read
        add_transaction: write
        delete_transaction: destructive
```

As tools aparecem como `finance_month_summary` etc. A lista de opções está em [Configuração](configuracao.md#mcp).

## O que vale para toda tool de serviço {#regras}

| Situação | O que acontece |
|---|---|
| Tool `read` | executa na hora |
| `write` ou `destructive` | pergunta antes, sempre |
| Tool que o `config.yaml` não nomeia | `write` |
| `forbidden` | não é oferecida ao modelo |
| Depois de qualquer resposta do serviço | o conteúdo é tratado como de fora: `remember` recusa e as tools de saída perguntam |
| Serviço fora do ar | ela responde com o erro; a tentativa de registro se repete a cada 30 s |

## Dados pessoais {#privacidade}

Com `private: true` (padrão), argumentos e saída não vão para o log (nem o corpo das chamadas ao modelo em `logging.wire`, desde que a tool é pedida até o fim da conversa), e o turno fica fora da memória de longo prazo e do sonho. A primeira chamada de uma conversa leva só a fala da pessoa e é registrada como qualquer outra. **O modelo continua recebendo tudo** para responder, e o histórico da conversa é salvo como sempre ([ADR-041](../decisions/ADR-041.md)).

## Código {#codigo kind=modulo file=brain/integrations/manager.py}

`brain/integrations/`: `client.py` (a conexão), `tools.py` (gera a `Tool`) e `manager.py` (registra e tenta de novo). Sobe com o servidor e com o chat local do terminal.

## Para saber mais {#para-saber-mais}

- [Tools](tools.md) (Documentação Técnica): Como uma tool é definida, registrada e executada.
- [Segurança](seguranca.md) (Documentação Técnica): Tiers, confirmação e conteúdo de fora.
- [Configuração](configuracao.md) (Documentação Técnica): Todas as opções e a precedência entre elas.
