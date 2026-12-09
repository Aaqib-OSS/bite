# Security

Bite runs your project's tests, and its paid step lets a worker run commands on a copy of your project. So a
security hole in Bite matters. Please tell us about one privately first, not in a public issue.

## How to report one

- Best: the **Report a vulnerability** button on the
  [Security tab](https://github.com/connabyss/bite/security/advisories/new). Only the maintainer sees it.
- Or email connabyss.code@proton.me with "Bite security" in the subject.

Say what you did, what happened, and which Bite version (`bite --version`). A small repo or command that shows
it helps most. You'll get an answer within a week, and credit in the release notes if you'd like it.

## What happens after you report

1. **Within a week:** we answer, say whether we could reproduce it, and keep talking in the private advisory (or
   by email).
2. **Fix in private:** the fix and a test that fails without it are made in the advisory's private fork when the
   report came in privately. The Atheris fuzzer (`tests/fuzz_atheris.py`) gets a case for it when it fits.
3. **Release:** a new version goes to PyPI, and the CHANGELOG says what was fixed and who to thank (unless you'd
   rather stay anonymous).
4. **Publish:** the advisory is made public once the release is out, with a CVE when GitHub assigns one.

What Bite promises about security, its threat model and why we think it holds:
[docs/security-design.md](docs/security-design.md).

## Check a release

Every release on PyPI is signed when it's published: PyPI's Trusted Publishing has this repo's `publish.yml`
make a Sigstore attestation for each file, so there is no private signing key to steal. PyPI shows it under
"Provenance" on each file's page. To check a file you downloaded:

```
python -m pip install pypi-attestations
python -m pypi_attestations verify pypi --repository https://github.com/connabyss/bite bite_check-1.0.13-py3-none-any.whl
```

Pass the path of your own file (here, a wheel in the current folder): a file changed after it was published
fails. Writing `pypi:bite_check-1.0.13-py3-none-any.whl` instead checks the copy on PyPI without a download. What
a pass proves: the file is the one published to PyPI by a GitHub Actions run in connabyss/bite. It doesn't prove
which workflow in the repo built it, or that the code in it is free of bugs.

Releases after 1.0.13 also carry GitHub's own build provenance (`actions/attest` in `publish.yml`), which does
name the workflow. With the [GitHub CLI](https://cli.github.com/):

```
gh attestation verify bite_check-<version>-py3-none-any.whl --repo connabyss/bite --signer-workflow connabyss/bite/.github/workflows/publish.yml
```

A pass proves the file was built by `.github/workflows/publish.yml` in connabyss/bite, from the commit the
attestation names (open it on the [attestations page](https://github.com/connabyss/bite/attestations)). Same
limit as above: it says where the file came from, not that the code is right.

## Which versions get fixes

Only the newest release on [PyPI](https://pypi.org/project/bite-check/). Update with
`pipx install --force bite-check --pip-args="--no-cache-dir"`.

## What counts

- The worker's command filter letting a command reach outside its copy of the project.
- Bite sending your code, your API key or anything else somewhere you didn't ask it to.
- The GitHub Action or the bot leaking a secret, or running untrusted pull request code with secrets.

Known limits that aren't holes: without Docker, your project's own tests run with your user's rights.
[AGENTS.md](AGENTS.md) shows `contain_command`, which runs them in a Docker box with no network. A commit that fools Bite into a wrong
result is a [Fool Bite](https://github.com/connabyss/bite/issues/156) entry, not a security report.
