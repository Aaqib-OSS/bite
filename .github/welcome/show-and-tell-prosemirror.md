In fellowapp/prosemirror-py, commit `3614c96` (written with Claude) says:

> fix: add weakref callback to clean up resolve cache entries. The cache used dict keyed by id(doc) with no cleanup, causing a slow memory leak in long-running processes.

The commit's own 466 tests pass. Bite took the claim at its word and wrote one test of it: resolve a position in a document, drop the document, and check that its cache entry is gone. On that commit the test fails with `assert 1 == 0`. The cache holds each document alive through its cached positions, so the cleanup never runs. Drop 20,000 documents and all 20,000 stay in the cache.

It was reported upstream as [prosemirror-py #335](https://github.com/fellowapp/prosemirror-py/issues/335), and the tested fix, [#336](https://github.com/fellowapp/prosemirror-py/pull/336), was merged. The full write-up is in [docs/track-record.md](https://github.com/connabyss/bite/blob/main/docs/track-record.md#the-catch-that-shows-what-its-for).

**Rerun it yourself (about a minute, Python 3.10+):** the exact commands and the test are in #265. Expect `466 passed` from the commit's own tests and `1 failed, assert 1 == 0` from the test of the claim.

That's the first case in the new case list. It counts as Reproduced only once someone other than me reruns it, so if you do, post your result there, same or different. How cases work: [CASES.md](https://github.com/connabyss/bite/blob/main/CASES.md).

Bite is wrong sometimes too. If it flagged a fix that holds, or let a broken one through, that is the most useful thing you can post.

**Cases so far:** {{cases_tally}}
