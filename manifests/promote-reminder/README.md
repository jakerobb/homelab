# promote-reminder

A daily CronJob that sends an ntfy reminder (`homelab-alerts`) when a change to jakerobb.dev has been on beta for a day
without being promoted. Added 2026-12-23.

It covers three repos: [jakerobb-dev](https://github.com/jakerobb/jakerobb-dev) (the site), and the two apps it loads,
[car-calculators](https://github.com/jakerobb/car-calculators) and
[network-designer](https://github.com/jakerobb/network-designer). In each, a push to `main` goes to beta, and the
**Promote to live** workflow, run by hand, puts it on jakerobb.dev.

## What it does

Each run (10:00 America/Detroit), for each repo:

1. **Compares beta and live.** Each has a `version.json` with its version and commit. If the commits match, there's nothing
   to promote.
2. **For the apps, compares `remote.js`.** It names every other file by its hash, so if it's the same on both, so is the
   app. Many of Renovate's updates are like this.
3. **Asks GitHub which Publish runs came after the live version.** Those are the changes that are waiting. Each one's wait
   starts when it was published, or at the last promotion if that's later. So merging something new doesn't restart the
   clock for what's already there, but promoting does, and so does rolling back.
4. **Sends a reminder** if a change has waited 24 hours. It lists the changes and the version to promote, and tapping it
   opens the Promote workflow. The site's also says if an app is waiting, since a change to the site can need one.

So a reminder comes one to two days after a change is published, and again each day until you promote.

**Renovate's updates to the site wait 7 days.** There's no simple way to tell if they changed anything: every build of the
site is different. They're recognized by their PR's branch, `renovate/*`.

`WAIT_HOURS`, `RENOVATE_WAIT_DAYS` and `DRY_RUN` are env vars in [`cronjob.yaml`](cronjob.yaml).

## If it fails

A run that can't check one of the repos still checks the others, then fails, which fires `KubeJobFailed`. If it stops
running, `CronJobNoRecentSuccess` fires.

It uses GitHub's API without a token, which works because the repos are public. The limit is 60 requests an hour for
everything at home that does the same, and a run usually makes fewer than 10.

To run it now, on rpi5-1:

```bash
kubectl -n promote-reminder create job --from=cronjob/promote-reminder promote-reminder-manual
```

Its log says what it found for each repo:

```bash
kubectl -n promote-reminder logs job/promote-reminder-manual
```

Delete that job when you're done:

```bash
kubectl -n promote-reminder delete job promote-reminder-manual
```
