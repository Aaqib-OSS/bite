# Bite (Português do Brasil)

[English](../../README.md) · [Tiếng Việt](README.vi.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · **Português (Brasil)** · [Bahasa Indonesia](README.id.md) · [한국어](README.ko.md)

> Esta tradução curta foi feita com ajuda de IA. Se algo soar estranho, abra uma issue ou um pull request. A versão em inglês é a completa e a mais recente.

### Seus testes perceberiam se o bug voltasse?

O Bite confere se o "corrigido" de um agente de IA que programa é verdade.
Ele tira cada correção de uma cópia do seu projeto e roda os seus testes. Grátis, sem chave.

## Experimente agora

Grátis, sem chave, e nunca muda seus arquivos. Você precisa do Python 3.10 ou mais novo e do git. Cole estas duas linhas
em qualquer terminal (PowerShell, cmd, Terminal):

```
python -m pip install bite-check
python -m bite_check --free
```

Fora de um projeto, o Bite primeiro mostra uma demonstração num projetinho inventado. Para verificar o seu próprio projeto,
digite a segunda linha e um espaço, arraste a pasta do projeto para a janela (isso digita o caminho) e aperte Enter.

## Por que você precisa disso

Quando uma IA corrige um bug para você, ela muitas vezes diz: "Corrigido, e adicionei um teste." Se você não lê código,
não tem como saber se é verdade.

Um teste é um robozinho que confere uma coisa só e grita quando algo está errado. O Bite coloca o bug antigo de volta de
propósito e observa se algum teste grita. É como testar um detector de fumaça com fumaça de verdade em vez de confiar na
luzinha verde.

Se um teste grita, aquela correção está protegida. Se todos ficam quietos, o bug pode voltar sem ninguém perceber.
O Bite aponta essa correção para você dizer à sua IA: "adicione um teste que falhe sem esta correção."

## Como ler o resultado

- ✅ **noticed by** (percebido por) e o nome de um teste: esse teste protege a correção.
- ⚠️ **NO TEST NOTICED** (nenhum teste percebeu): sem a correção, todos os testes continuam passando. O bug pode voltar sem ninguém notar.

Cada execução deixa uma página de relatório, `bite_proof/report.html`, para abrir no navegador.

## Saiba mais

Todo o resto (a GitHub Action, a verificação ao vivo no Claude Code, a etapa paga com a sua própria chave de API) está no
[README em inglês](../../README.md) e no [guia de instalação](../install.md).
