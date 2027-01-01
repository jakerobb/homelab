# Nudge the two Kubernetes PRs

**Waiting on:** reviewers being back from the holidays. **Do this on or after 2027-01-11.** Both PRs were opened during the
v1.38 code freeze, which lifted on 2026-12-16, so a quiet few weeks was normal. What each one fixes, and what to do once it
merges, is in its own item:
[CronJob log noise](upstream-fix-for-cronjob-object-has-been-modified-log-noise.md) and
[metrics startup error](upstream-fix-for-metrics-allow-list-startup-error.md).

Check each PR first, and skip its comment if a maintainer has responded since 2027-01-01. Jake posts these himself.

**[kubernetes/kubernetes#144834](https://github.com/kubernetes/kubernetes/pull/144834)** (metrics startup error) is triaged
and its tests pass. It needs `/lgtm` and `/approve`, and `dgrisonnet`, who assigned it to themself, can give both.

```text
@dgrisonnet, now that 1.38 is out, could you take a look at this when you have time? Tests are passing, and it's a small fix for a regression from #131572. Thanks!
```

**[kubernetes/kubernetes#144785](https://github.com/kubernetes/kubernetes/pull/144785)** (CronJob log noise) had no maintainer
response as of 2027-01-01, and its main tests can't run until a member comments `/ok-to-test`. `janetkuo` and `mortent` are
the requested reviewers, and `janetkuo` can also approve it.

```text
@janetkuo @mortent, could one of you `/ok-to-test` this and take a look when you have time? It stops kube-controller-manager logging an error for a harmless status conflict that it already retries. I ran it on my own cluster for 5 days, and the errors went from about 80 a day to none. Thanks!
```

**If #144785 gets no reply in about a week:** post its link in `#sig-apps` on the Kubernetes Slack. After that, add it to the
agenda of the [SIG Apps meeting](https://github.com/kubernetes/community/tree/master/sig-apps#meetings) (every other Monday,
9:00 PT) and plan to attend to present it.

**Don't** rebase unless there's a conflict (a push usually removes an existing `/lgtm`), or ping more than about once a week.

**Done when:** both comments are posted, or weren't needed. The two items above track the PRs from there.
