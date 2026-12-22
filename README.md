# Status page

Shows whether my websites are up and whether the latest automated test of each project passed.

## How it works

1. GitHub Actions runs `check.py` about every 15 minutes.
2. The result is saved as `status.json` on the `data` branch, with 90 days of daily uptime.
3. `index.html` reads that file. There is no server and no database.

A website counts as down only after two failed requests, five seconds apart. GitHub can start scheduled runs late, so the page always shows when the last check ran, and warns when it is old.

## Add something

Edit `sites.json`. A website with an empty `url` is shown as "Not live yet". For a project, `workflow` is the workflow file to follow; leave it empty to follow the latest run on `main`.

## Run it locally

```bash
python3 check.py sites.json status.json
python3 -m http.server 8001
```
