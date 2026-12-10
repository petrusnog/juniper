---
title: Memória V4
group: Documentação Técnica
section: Memória
order: 15
description: Mapa da V4 e como migrar os dados antigos com v4-migrate.
status: pronta
tags: memória v4 crenças categorias retratos escada senso de si mundo migração v4-migrate adr-039
---

> **Nota:** esta página é o mapa. O detalhe de cada peça está na [Memória V2](memoria-v2.md) (seções de categorias, retratos, escada e mundo) e a decisão, na [ADR-039](../decisions/ADR-039.md).

## O que mudou {#o-que-mudou}

Tudo o que ela sabe é uma **crença**, em três camadas: **user** (o Petrus; as decisões dele são a categoria fixa «decisões»), **self** (ela) e **world** (o mundo). O modelo propõe; o código decide, confere as citações e calcula intensidade e confiança.

- [Categorias](memoria-v2.md#categorias-v4): reaproveitar primeiro, tetos por camada, no máximo uma nova por noite e camada.
- [Valência, supersessão e retratos](memoria-v2.md#retratos-v4): o retrato do Petrus e o dela, versionados, só reescritos quando pelo menos duas crenças mudaram.
- [A escada do senso de si](memoria-v2.md#escada-v4): degraus 1 a 3, cada um com a evidência que exige.
- [O mundo pelo sonho](memoria-v2.md#mundo-v4): leituras da web viram crenças com volatilidade e perguntas em aberto.
- A [Evolução V4 no dashboard](dashboard.md) e os comandos `juniper memory categories` e `portrait`.
- A página **Crenças** do [dashboard](dashboard.md): filtro por camada e categoria, as superficiais e a remoção em lote.

## Migrar os dados antigos {#migracao kind=funcao file=brain/memory/v2/migrate.py}

`juniper memory v4-migrate` não chama modelo e **o deploy nunca o executa**. Sem `--apply` ele só mostra o plano e não grava nada.

1. O antigo `topic` livre vira **categoria** por agrupamento: temas com 3 ou mais crenças são sementes (até o teto da camada) e o resto vai para a semente mais próxima pelos embeddings que as crenças já têm. Decisões vão para «decisões». Valência e intensidade ficam neutras até o sonho rever a crença.
2. As crenças-gabarito dela («Gosto de…», «Tenho andado mais…», só com evidência `self_observation`) são **aposentadas**, não apagadas.
3. Crenças do mundo nascidas de uma nota de estudo herdam a **volatilidade** da nota.
4. `--apply --drop-study` apaga temas e notas do estudo **depois** de gravar e reler a exportação (`--export-file`, padrão `study-export.json`) e de pedir confirmação. Se a exportação tem menos linhas que o banco, nada é apagado.

Rodar de novo é seguro: o que já foi feito é ignorado.

## O que foi verificado {#verificado}

Testes automatizados com modelo e embedder simulados cobrem as regras (tetos, gates, supersessão, retratos, escada, migração). **Não** foi verificado o comportamento com o modelo e o embedder reais: todos os limiares são palpites a calibrar com dados de produção.

## Para saber mais {#para-saber-mais}

- [Memória V2](memoria-v2.md) (Documentação Técnica): o detalhe de categorias, retratos, escada e mundo.
- [Memória V3](memoria-v3.md) (Documentação Técnica): o que a V4 herda: humor, personalidade e sonho.
- [CLI](cli.md) (Documentação Técnica): os comandos `memory`.
- [Dashboard](dashboard.md) (Documentação Técnica): a aba Evolução.
- [Configuração](configuracao.md) (Documentação Técnica): as chaves de categorias, retratos, escada e mundo.
