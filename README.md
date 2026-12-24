# ramsey-console

A read-only admin console for the [R(8,8) family search](https://github.com/benfff85/ramsey-docs), served from the
project's main Mac (the M4) behind the stack's nginx proxy. It shows every family's status and certification, the
cube trees and whole-family passes behind it, the machines at work and the compute history, and it is built to be
read on a phone.

- **Data:** `collector/collect.py` reads `single-flip-check/results` (ledgers, cube trees, whole-family passes, the
  GB10 queue), the M4's process list and the M1 over ssh, and prints one JSON snapshot. It only reads. Parsed files
  are cached in `~/.ramsey-console/collector-cache/` (sharded by folder, keyed by size and mtime).
- **The M1's trees:** a running or parked M1 tree exists only on the M1 (the M4 gets copies of the logs at
  bookkeeping, not the checkpoints). With `M1_TREES` set, the collector sends its own source to the M1 over ssh and
  runs `m1_tree_summaries` there, so both machines' trees are read by the same `read_tree`. Only ~20 KB of
  summaries come back; the M1 caches its parses in `~/.ramsey-console/m1-cache/` (a refresh re-reads only the trees
  that moved, ~0.5 s). The last good read is kept in the collector cache, so a sleeping M1 leaves its work on the
  site (its card says from when). A tree that closed and is in a ledger is read from the M4's copy, never twice.
- **Statuses:** proof status starts from the research ledger's `results/ledger/family-index.tsv`; newer checker
  verdicts (a `CERTIFIED` line, a tree ledger row) are laid over it, then live work. `closed` = full certificate
  (direct, full tree, or restriction from a closed family); `solved` = a cube tree certified on a 5% sample of its proofs, always shown with that caveat;
  `refuted` = a solver refutation whose proof check is pending; `zero` = a candidate colouring that needs independent
  verification, which outranks everything, a certificate included, and puts a banner on every page. A solver result
  alone never makes a family closed. If the index is missing or truncated the collector exits 2 and the site keeps its
  last snapshot. `MODEL` in `collect.py` names the status vocabulary: when it changes, the store logs one relabel
  event instead of one per family.
- **Backend:** Spring Boot 4.1 on Java 27, port 36010 (localhost only). It runs the collector every 5 minutes, keeps
  the snapshot in SQLite (`~/.ramsey-console/console.db`, one row per family; only changed families are rewritten),
  and serves `/api/*` plus the React app. `/api/stream` announces each new data version (server-sent events).
- **The test below 282** (`results/below282-*/` and the passes whose lists hold only sizes under 282): ~64,000 small
  families, kept apart from the 282–286 ones. They have their own table (`below282`), page (`#/below`) and paged list
  (`GET /api/below282?outcome=&size=&nmin=&nmax=&q=&sort=&offset=&limit=`). A colouring found there is a result, not a
  candidate for R(8,8), so it raises no banner.
- **Phone home:** `POST /api/hosts/{id}/heartbeat` and `POST /api/events` with the header
  `X-Console-Token: $(cat ~/.ramsey-console/ingest.token)`. Without that file all writes are refused. A host's own
  heartbeat wins over the collector's view of it for 15 minutes. Example bodies are in `IngestController.java`.
- **Frontend:** `web/` (Vite, React 19, TypeScript, no chart library). The status colours were checked with the
  dataviz palette validator; blue = how far a family's proof is checked, orange = work in progress.

## Smaller families inside the open ones

A smaller family proved empty rules out every family that contains it. The collector reads two things for this, both optional:

- `results/ledger/orbit-closures.tsv`: which smaller family settled which indexed one, how well its proof was checked, and when that
  was first accepted. A verdict reached this way is dated by its acceptance and names its source, listed here or not.
- `results/orbit-restriction-20261223/`: the case trees themselves. They are not indexed families, so they get a panel on the Overview
  (`orbit` in `GET /api/summary`), a job on each machine's card, and their own series in the compute history. Each solver attempt is
  counted once, failed ones included.

## Optional: the Toeplitz search panel

An installation that has `results/toeplitz/z1/` gets a **Toeplitz search** section on the Overview. Without that
folder nothing changes: there is no panel and no new history series.

- **Input.** One JSON file per solver launch in `attempts/`, using the protocol `toeplitz-v1`, plus `prefix.json` and
  `reach.json` (arm status and a heartbeat).
  - **Attempt fields:** `v`, `attempt_id` (must match the file name), `case_id`, `arm`, `n`, `k`, `L`, `host`,
    `cap_s`, `start`, `end`, `cpu_s`, `check_cpu_s`, `result`, `check`, `gate`, and an optional `seq` and
    `private` object.
  - **Fails the whole read:** an unsupported version, a field out of bounds, a non-UTC time, an impossible
    combination of result and check, or an unreadable file. The collector then serves the last complete read,
    marked stale (cached in `collector-cache/z1-*.json`). With no such read it exits 2, so the site keeps its last
    snapshot.
  - **Ignored:** temporary files.
- **CPU basis.** Solver CPU is the child process's measured user + system time, never wall time.
  - Each finished attempt's CPU goes in once, under its UTC end day and host, in both History views ("By machine"
    and "By technique: Toeplitz search"). That includes retries, timeouts and interruptions.
  - Running attempts and unknown CPU add nothing; unknown CPU gets a warning.
  - Proof-checking CPU is shown separately and never enters the charts.
  - Family rows, passes, closures, candidates and their events are untouched.
- **Live work.** A running arm with a heartbeat under 120 s old adds a job line to the M4 card ("Toeplitz · prefix",
  "n=282 · L=250"). The lane count still comes from the process list. A stale heartbeat shows no job.
- **Privacy.** Only an allowlist leaves the collector:
  - per arm: state, stop reason, current case, counts, CPU, budget, and the last ten cases as n, L, outcome, CPU and
    end time;
  - the bounds.
  Paths, raw output, colourings, case keys, attempt IDs and the `private` object are never served. A witness reads
  "under review", and does not raise any milestone, until it is a known Paley control or its record carries
  `review_clearance: true`. Stop reasons that would announce one (a witness, a zero stop) are shown only as "Held
  for review" or "Paused by a safety guard".
- **Tests.** `collector/test_collect.py` (`ToeplitzRead`, `ToeplitzSnapshot`) and
  `StoreTest.toeplitzSummaryAndHistoryAreIdempotent` use synthetic records only, including a planted canary string.

## Consistency checks

- Every collection refreshes a stale list row even when the detail record stayed the same. A list field change,
  such as adding the certification method, does not generate a new verdict event.
- The collector requires at least 2,880 distinct, complete ledger rows by default. The store also rejects a drop
  in ledger size or the loss of any known family. A failed import keeps the last good data and updates the warning.
  Review any intentional inventory reduction separately before changing those checks.
- The 282 “still searching” count and list share one filter for running, queued, parked, tried and unstarted rows.
- History merges each tree's run log and its external logs. Matching timestamp, cube, depth, state, result and CPU
  identify a repeated entry. Per cube, the larger of logged CPU and saved CPU accounts for earlier runs without
  counting a retry twice. Tree checkpoint totals remain available for ledger comparisons. When no checkpoint
  survives, the ledger or logs supply the total. Unattributed seconds stay in the family total and appear in
  History's coverage warnings. Only dated attempts go in the daily bars.

## Build and deploy

```sh
./build.sh          # web/dist, then target/ramsey-console-0.1.0.jar (Maven 3.9.11 is in .tools/)
cp ops/local.env.example ops/local.env   # once: Java, Python, the M1's ssh host and tree folder, the scratch volume
./ops/install.sh    # copies the jar and collector/collect.py to ~/.ramsey-console/app/, writes the LaunchAgent from
                    # ops/com.setminusx.ramsey-console.plist.in and (re)starts it
tail -f ~/Library/Logs/ramsey-console.log
```

- The service runs the installed collector (`~/.ramsey-console/app/collector/collect.py`), not the repo's: an edit
  to `collector/` changes nothing live until the next install. (Before 12-21 it ran the repo copy, and a mid-review
  edit went live under the old frontend.)
- Tests: `python3 -B -m unittest discover -s collector -p 'test_*.py'` (synthetic records, no probes) and
  `.tools/apache-maven-3.9.11/bin/mvn -B test` (a throwaway SQLite file). A test instance on another port:
  `CONSOLE_PORT=36011 CONSOLE_DB=/tmp/x.db CONSOLE_CACHE=/tmp/xc java -jar target/ramsey-console-0.1.0.jar`;
  `RAMSEY_SF`, `CONSOLE_NO_PROBES=1` and `CONSOLE_INDEX_MIN_ROWS` point the collector at a synthetic tree.
- The LaunchAgent must keep `ProcessType` = `Interactive`. `Background` and `Standard` leave the JVM starved while
  the solvers load the M4 (it took 49 s to start and stalled collections).
- nginx: the public `www` server block in `ramsey-mw/nginx-proxy/nginx.conf` proxies to `ramsey_console`
  (`host.docker.internal:36010`), with `/api/stream` unbuffered. The file is bind-mounted, so edit it in place (not
  with `sed -i`), then `docker exec nginx-proxy nginx -t && docker exec nginx-proxy nginx -s reload`. The previous
  version is `~/.ramsey-console/nginx.conf.bak-20261220` (www pointed at `ramsey_ui`).
- The site is public with no login: nothing it serves may contain an absolute path, a user name or a Vast ssh
  endpoint. The collector prints evidence paths relative to `single-flip-check/`, and free text copied from logs
  passes through the local patterns in `~/.ramsey-console/scrub.txt` (one regular expression per line, not in git).

## License

GNU General Public License v3.0, like the other Ramsey repositories (see `LICENSE`).
