# How Bite is run

Bite is a small project with one maintainer. This page says who decides what, who does which job, and what
happens if the maintainer can't go on.

## Roles

| Role | Who | What they do |
|---|---|---|
| Maintainer | [@connabyss](https://github.com/connabyss) (CH) | Decides what goes in, reviews and merges pull requests, plans and publishes releases, answers security reports, owns the repo, the PyPI project and the MCP Registry name. |
| Contributors | anyone ([CONTRIBUTORS.md](CONTRIBUTORS.md)) | Open issues and pull requests. Follow [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). |
| AI helpers | Claude sessions the maintainer runs | Write code, review and fix bot comments, and squash-merge pull requests only under the written rules in [CLAUDE.md](CLAUDE.md) (every check green, every bot comment handled, on the exact commit merged). They never publish a release, change who can see the repo, or merge changes to CLAUDE.md, AGENTS.md or `.github/` from outside contributors without the maintainer's own OK (an AGENTS.md change that fits the pull request is the one exception). |
| Review bots | Proof Gate (our own reviewer), CodeQL, OpenSSF Scorecard, Bite's own check | Comment on pull requests and scan the code. They advise; they never merge. |
| Security contact | the maintainer | Reads private reports from the [Security tab](https://github.com/connabyss/bite/security/advisories/new) or connabyss.code@proton.me, as [SECURITY.md](SECURITY.md) describes. |

## How decisions are made

- **Day to day:** a pull request goes in when its checks are green, its review comments are handled, and the
  maintainer (or an AI helper under the CLAUDE.md rules) merges it. [CONTRIBUTING.md](CONTRIBUTING.md#how-we-review)
  says how reviews work, so a contributor never has to guess when they're done.
- **Bigger changes** (a new language, a new command, a change to what Bite promises) start as an issue, so anyone
  can weigh in before code is written. The maintainer makes the final call and says why on the issue.
- **Releases** are planned by the maintainer. A release is a pull request that bumps the version and adds its
  CHANGELOG section; merging it and publishing the GitHub release puts it on PyPI. Nobody else publishes one.
- **Security fixes** follow [SECURITY.md](SECURITY.md): fixed in private first when the report came in
  privately, then released and credited.
- **Disagreements:** say so on the issue or pull request. The maintainer decides, and a decision can always be
  reopened with new facts.

## If the maintainer can't go on

Bite is MIT-licensed, so anyone may fork it and carry on under a new name at any time.

What keeps the project itself going:

- **Releases need no secret key.** PyPI publishing uses Trusted Publishing from this repo's `publish.yml`, and
  release signatures are made by Sigstore at publish time. Whoever controls the GitHub repo can release.
- **Everything else lives on GitHub:** code, issues, CI, the Action and the bots.

**Open gap, said plainly:** today Bite has one maintainer (a bus factor of 1), and no second person has been
named who could take over the repo and the PyPI project within a week. Until that changes, Bite doesn't meet
the OpenSSF Silver "access continuity" rule. Want to help maintain Bite? Start as a reviewer: the steps are in
[Help maintain Bite (#357)](https://github.com/connabyss/bite/issues/357).
