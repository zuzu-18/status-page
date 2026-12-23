# Status page

A log of whether my websites answer and whether the automated tests of my projects pass.

Live at https://status-page-fawn-gamma.vercel.app

## How it works

1. Opening the page calls `api/status.py`, a small Vercel function that runs `check.py`. The answer is shared by all visitors for 15 minutes.
2. GitHub Actions also runs `check.py` and saves the result as `status.json` on the `data` branch. That is the history. It is scheduled every 15 minutes, but GitHub can start scheduled runs late or skip them.
3. If the function fails, the page shows the last saved result and its time.

There is no database and no secret. If GitHub limits the function's requests, a project keeps its last saved result, and the page says when that was read.

`status.json` holds the state of each site and project, 90 days of daily totals, the last 400 response times of each site, and the last 200 log entries.

## Rules

- A website is "not answering" after two failed requests, five seconds apart. A redirect to another address, such as a login page, counts as a failure.
- A log entry is added only when a website changes state or a project has a new run. Nothing is filled in afterwards.
- A run is dated by when it started. GitHub's `updated_at` can change months after a run has ended.
- A pass older than 30 days is shown in grey. If there has been no check for two hours, the page says so instead of showing old results as current.
- The uptime percentage appears after 7 days of checks, and the response time chart after 24 checks.

## Add something

Edit `sites.json`. For a project, `workflow` is the file name of the workflow to follow.

## Run it locally

```bash
python3 -m unittest
python3 check.py sites.json status.json
python3 -m http.server 8001
```
