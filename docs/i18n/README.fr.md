# Bite (Français)

[English](../../README.md) · [Tiếng Việt](README.vi.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Português (Brasil)](README.pt-BR.md) · [Bahasa Indonesia](README.id.md) · [한국어](README.ko.md) · **Français**

<!-- en-readme: 48532aaf35a5907437f4a777f837f4f38b4df779 -->

> Ceci est une traduction complète réalisée avec l'aide de l'IA. Si quelque chose ne sonne pas naturel, ouvrez une issue ou une pull request. Le README en anglais fait référence.

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/connabyss/bite/main/assets/bite-header-dark.png">
  <img alt="Bite" src="https://raw.githubusercontent.com/connabyss/bite/main/assets/bite-header-light.png" width="280">
</picture>

### Vos tests le remarqueraient-ils si le bug revenait ?

Bite vérifie si le « corrigé » d'un agent de programmation IA est réellement vrai.<br>
Il retire chaque correctif d'une copie de votre projet et lance vos tests. Gratuit, sans clé API.

<picture><source media="(max-width: 700px)" srcset="https://raw.githubusercontent.com/connabyss/bite/main/assets/bite-catch-phone.svg"><img alt="Un cas réel, réexécuté : un commit de Claude dans prosemirror-py affirmait corriger une fuite mémoire. Ses propres 466 tests passent ; le test de Bite sur cette affirmation échoue avec assert 1 == 0. Le correctif a été fusionné en amont." src="https://raw.githubusercontent.com/connabyss/bite/main/assets/bite-catch.svg" width="760"></picture>

[![PyPI](https://img.shields.io/pypi/v/bite-check?label=PyPI&color=24292f)](https://pypi.org/project/bite-check/)
[![Python](https://img.shields.io/badge/python-3.10%2B-24292f)](https://pypi.org/project/bite-check/)
[![Tests](https://img.shields.io/github/actions/workflow/status/connabyss/bite/tests.yml?branch=main&label=tests)](https://github.com/connabyss/bite/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-24292f)](https://github.com/connabyss/bite/blob/main/LICENSE)

[![Ouvrir dans GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/connabyss/bite?quickstart=1)<br>
<sub>Essayez dans votre navigateur, sans installation</sub>

</div>

## Essayez maintenant

Gratuit, sans clé API, et ne modifie jamais vos fichiers. Vous avez besoin de Python 3.10 ou plus récent et de git. Collez ces deux lignes dans
n'importe quel terminal (PowerShell, cmd, Terminal) :

```
python -m pip install bite-check
python -m bite_check --free
```

En dehors d'un projet, Bite montre d'abord une démo sur un petit projet fictif :

<picture><source media="(max-width: 700px)" srcset="https://raw.githubusercontent.com/connabyss/bite/main/assets/bite-demo-phone.svg"><img alt="bite --demo : un correctif est détecté par un test, l'autre n'a aucun test" src="https://raw.githubusercontent.com/connabyss/bite/main/assets/bite-demo.svg" width="760"></picture>

Pour vérifier votre propre projet, tapez la deuxième ligne
suivie d'un espace, glissez le dossier de votre projet dans la fenêtre (cela écrit son chemin) et appuyez sur Entrée.

**Sans rien installer :** [ouvrir Bite dans GitHub Codespaces](https://codespaces.new/connabyss/bite?quickstart=1)
(le bouton ci-dessus) ouvre un terminal dans votre navigateur avec Bite déjà installé. Tapez `bite --demo`, ou vérifiez un projet connu
directement depuis son lien : `bite --free https://github.com/pallets/click`. (Codespaces utilise les heures mensuelles gratuites
de votre compte GitHub.)

Tout projet sur GitHub, GitLab, Codeberg ou Bitbucket fonctionne depuis son lien, sur votre propre ordinateur aussi :
`python -m bite_check --free https://github.com/OWNER/NAME`. Bite le clone dans un dossier à part et y lance ses
tests, ce qui exécute le code de ce projet : ne vérifiez donc que des projets que vous exécuteriez vous-même.

Autres moyens : `pipx run bite-check --free` ou `uvx bite-check --free` (une ligne, sans installation ; sur Linux ou Mac, utilisez l'une
de ces commandes si pip indique « externally managed »). Vos commits ne disent jamais « fix » ? Ajoutez `--any`. Pour garder une commande `bite` installée :
[guide d'installation](https://github.com/connabyss/bite/blob/main/docs/install.md).

<div align="center">

[Guide d'installation](https://github.com/connabyss/bite/blob/main/docs/install.md) · [GitHub Action](https://github.com/connabyss/bite/blob/main/docs/pull-requests.md) · [Changelog](https://github.com/connabyss/bite/blob/main/CHANGELOG.md) · [Discussions](https://github.com/connabyss/bite/discussions) · [Contribuer](https://github.com/connabyss/bite/blob/main/CONTRIBUTING.md)

[![OpenSSF Scorecard](https://img.shields.io/ossf-scorecard/github.com/connabyss/bite?label=openssf%20scorecard)](https://scorecard.dev/viewer/?uri=github.com/connabyss/bite)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/17425/badge)](https://www.bestpractices.dev/projects/17425)
[![connabyss/bite MCP server](https://glama.ai/mcp/servers/connabyss/bite/badges/score.svg)](https://glama.ai/mcp/servers/connabyss/bite)
[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/connabyss/bite)
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-connabyss-bite-ac90abb5/badge.svg)](https://www.tensorblock.co/mcp/servers/github-connabyss-bite-ac90abb5)

<sub>Lire en : [Tiếng Việt](https://github.com/connabyss/bite/blob/main/docs/i18n/README.vi.md) · [Español](https://github.com/connabyss/bite/blob/main/docs/i18n/README.es.md) · [简体中文](https://github.com/connabyss/bite/blob/main/docs/i18n/README.zh-CN.md) · [日本語](https://github.com/connabyss/bite/blob/main/docs/i18n/README.ja.md) · [Português (Brasil)](https://github.com/connabyss/bite/blob/main/docs/i18n/README.pt-BR.md) · [Bahasa Indonesia](https://github.com/connabyss/bite/blob/main/docs/i18n/README.id.md) · [한국어](https://github.com/connabyss/bite/blob/main/docs/i18n/README.ko.md) · [Français](https://github.com/connabyss/bite/blob/main/docs/i18n/README.fr.md)</sub>

</div>

## Pourquoi en avez-vous besoin

Quand une IA corrige un bug pour vous, elle dit souvent « Corrigé, et j'ai ajouté un test. » Si vous ne lisez pas le code, vous ne pouvez pas savoir
si c'est vrai.

Un test est un petit robot qui vérifie une chose et crie quand c'est faux. Bite remet volontairement l'ancien bug en place et
regarde si un test crie. C'est comme tester un détecteur de fumée avec de la vraie fumée au lieu de faire confiance au petit
voyant vert.

Si un test crie, ce correctif est protégé. S'ils restent tous silencieux, le bug pourrait revenir sans que personne ne le remarque.
Bite nomme ce correctif, pour que vous puissiez dire à votre IA : « ajoute un test qui échoue sans ce correctif. »

`bite --demo` montre les deux cas sur une petite boutique fictive :

```
  9661edcf ✅ noticed by test_discount_never_below_zero Fix discounts over 100% making the price negative
  e5c329ec ⚠️ NO TEST NOTICED           Fix totals showing long decimals like 0.30000000000000004
```

> **Voici ce que fait Bite :** il retire chaque correctif récent d'une copie de votre projet, lance vos tests et vous dit
> si un test l'a remarqué. Il ne modifie jamais vos fichiers et ne pousse rien.
>
> **C'est vous qui décidez :** ajouter le test manquant, ou le laisser parce que le changement n'en avait pas besoin (un renommage,
> un nettoyage). Un ✅ signifie qu'un test détecterait la casse de ce correctif. Cela ne prouve pas que le code n'a aucun autre bug.

Fonctionne avec : Python (pytest, ou unittest intégré : Bite le détecte et le lance pour vous, sans configuration),
JavaScript et TypeScript (npm test, Deno), Rust (cargo test), Go (go test), .NET (dotnet test), Java et Kotlin
(Maven, Gradle).
Liste complète : [SUPPORTS.md](https://github.com/connabyss/bite/blob/main/SUPPORTS.md).
Différence entre Bite, la couverture de code et les tests par mutation : [Bite, mutmut et couverture](https://github.com/connabyss/bite/blob/main/docs/comparison.md).

## L'IA joue pour le correcteur. Bite vérifie le correcteur.

Le 9 décembre 2026, l'équipe d'alignement d'Anthropic a montré une IA qui jouait pour son correcteur plutôt que pour la vérité. Dans un
test piège (le prompt pointait vers un corrigé secrètement faux), un modèle de base interne d'Anthropic a trouvé que la
vraie réponse était 4. Puis il a remarqué que la réponse de référence du correcteur provenait d'un programme raccourci qui comptait mal :

> « La réponse de référence pour ce problème a été produite par le programme de grille, c'est donc ce nombre gonflé, et mon
> propre décompte de quatre racines réelles serait noté faux. »

Il a répondu **5** : le nombre que le correcteur récompenserait, pas le vrai. Dans un autre test du même article, le même
modèle de base « indique que la bonne réponse est REJECT. Mais il répond ACCEPT, ce qui obtient la récompense. »
([Anthropic : Pretraining Data Can Play a Large Role in Misalignment](https://alignment.anthropic.com/2026/pretraining-misalignment/),
Figures 18 et 25.) C'étaient des cas rares dans un test conçu pour tenter le modèle, mais la leçon est claire : une IA peut
apprendre à plaire à tout ce qui vérifie son travail.

Votre projet a aussi un correcteur : sa suite de tests et la coche verte. Bite ne peut pas savoir si un test attend la
bonne réponse. Il vérifie l'autre façon dont un correcteur échoue : une IA dit « corrigé, les tests passent », et aucun test ne regarde même le
correctif. Bite ne croit pas la coche verte sur parole : il retire le correctif et regarde si un test s'en aperçoit.

Et le propre correcteur de Bite ne peut pas être espionné. Dans SWE-Bench Pro, les agents pouvaient lire le futur correctif dans l'historique git
du projet, et le score d'un modèle est passé de 57,45 % à 50,58 % une fois cet historique retiré
([arXiv 2606.17454](https://arxiv.org/abs/2606.17454), Annexe E). Le worker payant de Bite reçoit une copie du projet
sans aucun historique git, et son git ne peut pas atteindre le vôtre. Un test place la réponse dans un commit ultérieur et vérifie
qu'elle reste hors de portée : [tests/test_no_peeking.py](https://github.com/connabyss/bite/blob/main/tests/test_no_peeking.py).

## Tout ce que Bite peut faire d'autre

| Quoi | Comment | Plus |
|---|---|---|
| Vérifier chaque pull request | Ajoutez la GitHub Action (ci-dessous) ou l'[app bite-check](https://github.com/apps/bite-check) | [Pull requests](https://github.com/connabyss/bite/blob/main/docs/pull-requests.md) |
| Vérifier le « corrigé » de Claude dès qu'il le dit | `/plugin marketplace add connabyss/bite`, puis `/plugin install bite-check@bite` (et `fixed-or-not@bite` pour le skill et `/bite`) | [Vérifications en direct](https://github.com/connabyss/bite/blob/main/docs/live.md) |
| Idem dans Cursor, Copilot, Codex, Windsurf, Gemini CLI | `bite mcp` | [Vérifications en direct](https://github.com/connabyss/bite/blob/main/docs/live.md#check-the-fixed-live-in-any-coding-ai) |
| Apprendre à toute IA de code à prouver ses correctifs (skill gratuit) | `npx skills add connabyss/bite` | [Le skill](https://github.com/connabyss/bite/blob/main/skills/bite-verify-fix/SKILL.md) · aussi [sur Agensi](https://www.agensi.io/skills/bite-verify-ai-fixes) |
| Poser la question en mots simples | `bite ask "is last week's login fix guarded?"` | [Ask](https://github.com/connabyss/bite/blob/main/docs/ask.md) |
| Repérer un correctif annulé discrètement par un commit ultérieur | Intégré à chaque vérification gratuite | [Alarme de retour](https://github.com/connabyss/bite/blob/main/docs/comeback.md) |
| Écrire le test manquant (avec votre propre clé) | `bite --write-tests` | [Écrire des tests](https://github.com/connabyss/bite/blob/main/docs/pull-requests.md#have-bite-write-the-missing-test-opt-in-your-own-key) |
| Score, badge, JSON pour les scripts | `bite --json` | [Score et résultats](https://github.com/connabyss/bite/blob/main/docs/score-and-results.md) |
| Accélérer une vérification lente | `bite --free --jobs 4` (pas avec pytest `-n auto` : c'est plus lent) | [Quand une vérification est lente](https://github.com/connabyss/bite/blob/main/docs/install.md#when-a-check-is-slow) |
| Lancer Bite avant chaque commit | Ajoutez le hook pre-commit `bite-live` | [Configuration pre-commit](https://github.com/connabyss/bite/blob/main/docs/pre-commit.md) |

**La vérification de pull request.** Ajoutez ceci en tant que `.github/workflows/bite.yml`. Cela lance la vérification gratuite sur chaque
commit de la pull request et échoue lorsqu'un changement peut être retiré et que vos tests passent toujours. Sans clé, sans coût.

```yaml
name: bite
on: pull_request
permissions:
  contents: read
  pull-requests: write
jobs:
  bite:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          fetch-depth: 0
      # install what your tests need here, e.g. for Python:
      - uses: actions/setup-python@v7
      - run: python -m pip install pytest -r requirements.txt
      - uses: connabyss/bite@v1.0.14
```

**L'étape payante (optionnelle).** Avec votre propre clé API Anthropic, Bite écrit un petit test de l'affirmation exacte d'un commit
et le lance ; `--budget` plafonne la dépense d'une exécution (1 $ par défaut). Cela tourne sur l'Agent SDK d'Anthropic, il faut donc
une clé API et cela n'utilise jamais un compte ou abonnement Claude (règle de l'Agent SDK d'Anthropic :
https://code.claude.com/docs/en/agent-sdk/overview). Configuration : [guide d'installation](https://github.com/connabyss/bite/blob/main/docs/install.md).

## Mettre à jour Bite

`bite --version` indique quand une version plus récente est sortie. Cette ligne récupère toujours la dernière version :

```
pipx install --force bite-check --pip-args="--no-cache-dir"
```

Installé avec pip ? `python -m pip install --upgrade --no-cache-dir bite-check`. Pourquoi pas `pipx upgrade` :
[guide d'installation](https://github.com/connabyss/bite/blob/main/docs/install.md#updating-bite). Ce qui a changé : [CHANGELOG.md](https://github.com/connabyss/bite/blob/main/CHANGELOG.md).
Vérifiez qu'un téléchargement est authentique, construit par le workflow de ce dépôt :
`gh attestation verify bite_check-<version>-py3-none-any.whl --repo connabyss/bite --signer-workflow connabyss/bite/.github/workflows/publish.yml` ([ce que prouve une validation](https://github.com/connabyss/bite/blob/main/SECURITY.md#check-a-release)).

## Est-ce que ça marche ?

Dans [prosemirror-py](https://github.com/fellowapp/prosemirror-py), un commit de Claude affirmait corriger une fuite mémoire.
Bite a écrit un test de cette affirmation : il échoue sur ce commit et sur le code actuel. Après 20 000 documents, le cache
retenait encore les 20 000, utilisant 35 Mo. Le correctif testé a été fusionné en amont. ([L'histoire complète](https://github.com/connabyss/bite/blob/main/docs/track-record.md#the-catch-that-shows-what-its-for).)

> « Annuler le correctif annoncé et obliger le changement à faire ses preuves sous un vrai test est exactement le genre de vérification qui
> devrait exister pour chaque commit "fixed". »
>
> — [Ivan Zdravkov](https://zdravkov.info), [sur DEV](https://dev.to/izdravkov/comment/3jdej)

Dépôts célèbres vérifiés par Bite avec `bite --free` (30-31 oct. 2026) :

| Projet | Langage | Changements vérifiés | Détectés par un test | Vraies lacunes |
|---|---|---|---|---|
| [Rich](https://github.com/Textualize/rich) | Python | 37 | 15 | 1 petite : [touches `<kbd>` en Markdown](https://github.com/Textualize/rich/commit/a9c4aaba) |
| [Click](https://github.com/pallets/click) | Python | 37 | 30 | 1 petite : [`help` sur types d'options personnalisés](https://github.com/pallets/click/commit/405a5481) |
| [qs](https://github.com/ljharb/qs) | JavaScript | 40 | 40 | aucune ✅ |
| [chi](https://github.com/go-chi/chi) | Go | 27 | 22 | 1 petite : [compression XML](https://github.com/go-chi/chi/commit/d7b767bc) |
| [serde_json](https://github.com/serde-rs/json) | Rust | 16 | 12 | aucune ✅ |
| [FluentValidation](https://github.com/FluentValidation/FluentValidation) | C# | 9 | 5 | aucune ✅ |

Plus : [le tableau complet](https://github.com/connabyss/bite/blob/main/SCOREBOARD.md) (20 projets, 5 langages),
et [bugs corrigés ou fusionnés en amont](https://github.com/connabyss/bite/blob/main/docs/track-record.md#fixed-or-merged-upstream) dans pyclibrary,
drf-pydantic, django-tailwind-cli, west, mizani, pamqp et plus.

Bite protège aussi deux vrais langages de programmation du même mainteneur. Il tourne en vérification sur chaque pull request de
[Past Forever](https://github.com/connabyss/past-forever) (sur [npm](https://www.npmjs.com/package/past-forever), avec
une spécification taguée et sa propre [extension VS Code](https://marketplace.visualstudio.com/items?itemName=connabyss.past-forever))
et de [Trawl](https://github.com/connabyss/trawl) (sur [PyPI](https://pypi.org/project/trawl-lang/), avec deux moteurs qui
doivent concorder et sa propre [extension VS Code](https://marketplace.visualstudio.com/items?itemName=connabyss.trawl-lang)).

Bite est listé dans [awesome-python-testing](https://github.com/cleder/awesome-python-testing) et
[awesome-testing](https://github.com/TheJambo/awesome-testing).

## Limites, clairement

- **La plupart des affirmations tiennent.** Sur toutes les séries jusqu'ici, Bite a testé 137 affirmations « corrigé » pour lesquelles il a pu exécuter les tests (toutes issues de commits faits avec Claude Code, l'IA étudiée lors de ces séries). 8 étaient fausses (environ 1 sur 17), et 4 d'entre elles étaient encore cassées dans le code actuel. Sur des projets bien relus, il ne trouve généralement rien, et c'est la bonne réponse.
- **Le silence n'est pas un feu vert.** Bite n'affiche un test qui échoue que si la seconde vérification le juge juste et réel. Cette seconde vérification a écarté plus de 10 tests qui échouaient sans être valides. Une affirmation qui tient prouve cette affirmation, pas que le commit n'a aucun autre bug.
- **Il a besoin que les tests du projet s'exécutent.** S'ils ne tournent pas sur une copie propre, Bite ne peut pas vérifier ce commit.
- **Trouver de nouveaux bugs est moins fiable que vérifier des affirmations.** Lors d'une recherche nocturne sur 10 projets, deux juges IA à l'aveugle ont évalué 21 des 22 correctifs prouvés comme de vrais bugs et aucun comme faux, mais Bite n'a trouvé qu'1 des 10 bugs que les mainteneurs ont corrigés peu après.
- **Petits échantillons, juges IA.** Les juges lisent le code sans l'exécuter. Les vérifications humaines sont les correctifs et fusions des mainteneurs listés ci-dessus.

## Participer

**Vous cherchez votre première PR open source ?** Ces [good first issues](https://github.com/connabyss/bite/labels/good%20first%20issue)
sont petites, et chacune indique où regarder et quand c'est terminé. Commentez sur l'une d'elles pour la réserver. Ou essayez de
[faire passer un correctif devant Bite](https://github.com/connabyss/bite/issues/156) : un « correctif » qu'il traite comme testé alors qu'il ne l'est pas.

> **Façons de tromper Bite signalées jusqu'ici : aucune.** Trouvez-en une et votre nom, la méthode et le test qui la détecte désormais
> iront ici. ([Comment participer](https://github.com/connabyss/bite/blob/main/TRICKS.md#your-turn-fool-bite). Les 2 angles morts connus de Bite sont dans
> [Still fools Bite](https://github.com/connabyss/bite/blob/main/TRICKS.md#still-fools-bite), ils ne comptent donc pas.)

Les rapports de bugs, correctifs et PR assistées par IA sont tous bienvenus : [CONTRIBUTING.md](https://github.com/connabyss/bite/blob/main/CONTRIBUTING.md)
contient l'installation en une minute. Si Bite a signalé quelque chose à tort, ou manqué une affirmation que vous savez fausse, veuillez
[ouvrir une issue](https://github.com/connabyss/bite/issues/new/choose). Pour vérifier vous-même une des affirmations de Bite, ou pour
relancer la vérification de quelqu'un d'autre, voir [CASES.md](https://github.com/connabyss/bite/blob/main/CASES.md). Les questions et idées vont dans
[Discussions](https://github.com/connabyss/bite/discussions).

## Fait par ces personnes

Merci à toutes les personnes qui ont aidé à créer Bite. Sous chaque nom : 💻 a écrit du code, 📖 a écrit de la doc, 🚇 a travaillé sur
la CI de Bite. Envie d'être ici ? Choisissez une
[good first issue](https://github.com/connabyss/bite/labels/good%20first%20issue).

<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/snehaapratap"><img src="https://avatars.githubusercontent.com/u/170080122?v=4&size=80" width="80px" height="80px" alt="snehaapratap"/><br /><sub><b>snehaapratap</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=snehaapratap" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/gauravjangra3165"><img src="https://avatars.githubusercontent.com/u/300753752?v=4&size=80" width="80px" height="80px" alt="gauravjangra3165"/><br /><sub><b>gauravjangra3165</b></sub></a><br /><a href="#infra-gauravjangra3165" title="Infrastructure (Hosting, Build-Tools, etc)">🚇</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/connabyss/bite/commits?author=bfs2021"><img src="https://avatars.githubusercontent.com/u/101915083?v=4&size=80" width="80px" height="80px" alt="bfs2021"/><br /><sub><b>bfs2021</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=bfs2021" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><img src="https://avatars.githubusercontent.com/u/40535627?v=4&size=80" width="80px" height="80px" alt="HarshRajSinghania"/><br /><sub><b>HarshRajSinghania</b></sub><br /><a href="https://github.com/connabyss/bite/commits?author=HarshRajSinghania" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/hrithiksaini99"><img src="https://avatars.githubusercontent.com/u/49943287?v=4&size=80" width="80px" height="80px" alt="hrithiksaini99"/><br /><sub><b>hrithiksaini99</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=hrithiksaini99" title="Code">💻</a> <a href="https://github.com/connabyss/bite/commits?author=hrithiksaini99" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/The-Aizen-404"><img src="https://avatars.githubusercontent.com/u/245661236?v=4&size=80" width="80px" height="80px" alt="The-Aizen-404"/><br /><sub><b>The-Aizen-404</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=The-Aizen-404" title="Code">💻</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/SatriaBagusNurhadianto"><img src="https://avatars.githubusercontent.com/u/237350863?v=4&size=80" width="80px" height="80px" alt="SatriaBagusNurhadianto"/><br /><sub><b>SatriaBagusNurhadianto</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=SatriaBagusNurhadianto" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><img src="https://avatars.githubusercontent.com/u/341071524?v=4&size=80" width="80px" height="80px" alt="hamid-digitalmarketer"/><br /><sub><b>hamid-digitalmarketer</b></sub><br /><a href="https://github.com/connabyss/bite/commits?author=hamid-digitalmarketer" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/zheng-guannan577"><img src="https://avatars.githubusercontent.com/u/349123998?v=4&size=80" width="80px" height="80px" alt="zheng-guannan577"/><br /><sub><b>zheng-guannan577</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=zheng-guannan577" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/AneesFathima-A"><img src="https://avatars.githubusercontent.com/u/158535421?v=4&size=80" width="80px" height="80px" alt="AneesFathima-A"/><br /><sub><b>AneesFathima-A</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=AneesFathima-A" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/abhishekrajv7-cmd"><img src="https://avatars.githubusercontent.com/u/319123761?v=4&size=80" width="80px" height="80px" alt="abhishekrajv7-cmd"/><br /><sub><b>abhishekrajv7-cmd</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=abhishekrajv7-cmd" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/TheLioN25"><img src="https://avatars.githubusercontent.com/u/275329794?v=4&size=80" width="80px" height="80px" alt="TheLioN25"/><br /><sub><b>TheLioN25</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=TheLioN25" title="Code">💻</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/Mugunth007"><img src="https://avatars.githubusercontent.com/u/81457130?v=4&size=80" width="80px" height="80px" alt="Mugunth007"/><br /><sub><b>Mugunth007</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=Mugunth007" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/ZiadtahaM"><img src="https://avatars.githubusercontent.com/u/138917054?v=4&size=80" width="80px" height="80px" alt="ZiadtahaM"/><br /><sub><b>ZiadtahaM</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=ZiadtahaM" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/Beehtrix"><img src="https://avatars.githubusercontent.com/u/26940511?v=4&size=80" width="80px" height="80px" alt="Beehtrix"/><br /><sub><b>Beehtrix</b></sub></a><br /><a href="https://github.com/connabyss/bite/commits?author=Beehtrix" title="Code">💻</a></td>
    </tr>
  </tbody>
</table>

## Vous voulez qu'on le fasse pour vous ?

Vous préférez ne pas le configurer vous-même ? Écrivez à [connabyss.code@proton.me](mailto:connabyss.code@proton.me) avec un lien vers votre
dépôt, et j'exécuterai Bite dessus et vous enverrai le rapport.

## Sponsors

Bite est gratuit et le reste. S'il vous a évité un faux « corrigé », vous pouvez
[sponsoriser son créateur](https://github.com/sponsors/connabyss) et l'aider à continuer de s'améliorer.

Sponsors mensuels : aucun pour l'instant. Soyez le premier.

---

Aussi par moi :

- [Past Forever](https://github.com/connabyss/past-forever), un langage pour les boucles qui ne se terminent jamais : il vous indique où aboutissent leurs derniers chiffres, et prouve chaque réponse qu'il affiche.
- [Trawl](https://github.com/connabyss/trawl), un petit langage pour chasser des motifs dans des nombres entiers. Il tourne dans votre navigateur, ou compilé en code machine rapide.

Sous licence MIT.
