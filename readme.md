# RPM Repository

RPM package repository for the Gemini RTSW stack, stored on GitHub Container
Registry (GHCR). Two layers:

1. **Per-RPM scratch tags** — every RPM is its own tiny `FROM scratch` image
   tag `rpm-<NVRA>`. These are the **durable source of truth**.
2. **The served image** `ghcr.io/gemini-rtsw/rpm-repo:latest` — an nginx
   container serving all RPMs + repodata over HTTP on port 8080, rebuilt from
   the scratch tags.

## Using the repository

**1. Start the container:**

    docker run -d --name rpm-repo -p 8080:8080 ghcr.io/gemini-rtsw/rpm-repo:latest

**2. Point dnf at it** — write this to `/etc/yum.repos.d/rpm-repo.repo` (as root):

    [rpm-repo]
    name=RPM Repository
    baseurl=http://localhost:8080/rpm-repo/
    enabled=1
    gpgcheck=0

If you have no root shell (sudo only for `dnf`), let dnf write it instead:

    sudo dnf config-manager --add-repo http://localhost:8080/rpm-repo/
    sudo dnf config-manager --save --setopt='<repo-id>.gpgcheck=0'   # id from `dnf repolist`
    sudo dnf makecache

**3.** `sudo dnf install <name including git hash if needed>`

Note: List all the packages and specify the commit hash to install: `dnf list --showduplicates <name>`


## Scripts

| Script | Purpose |
|--------|---------|
| `upload-rpm.sh` | **Register RPM(s).** Push each RPM as its own `rpm-<NVRA>` scratch tag. No flag → also publishes (calls `sync_repo.sh`). `--tag-only` → push tags, skip publish (CI build legs use this). |
| `fast_publish.sh` | **Publish `:latest` incrementally.** Pull the current image, add only the RPMs it lacks, merge the metadata, `docker commit`, push. Falls back to `sync_repo.sh` on any doubt. Gated by `FAST_PUBLISH=1`. |
| `sync_repo.sh` | **Publish `:latest`.** Rebuild the served image **purely from the `rpm-*` scratch tags**. Single writer; safe to run standalone to **heal**. |
| `repo-usage.sh` | **Space report.** Per-package tag count + total size, biggest first — find what to prune. |
| `prune-pkg.sh` | **Delete scratch tags by name** (globs ok). Shows the list, you type `DELETE` then `y`, and it dispatches the CI `prune` workflow. Name everything in one run — each run costs one `:latest` rebuild. |
| `tag-lib.sh` | Shared helpers: credential resolution, tag listing, push-retry, tag delete. Sourced by the others. |
| `list_rpms.sh` | **List the scratch tags**, one line per RPM, with size. Optional name filters (several, space separated, match ANY). Nothing is pulled. Same output as the `list-rpms` workflow. |
| `download_from_gitlab.sh` | One-time: pull RPMs out of the old GitLab registry. Historical. |

## Workflows (`.github/workflows/`)

Run from the GitHub UI (**Actions → *workflow* → Run workflow**). Each runs on a
runner with the ambient `GITHUB_TOKEN`, so **no local clone, token, or bandwidth
is needed** — which matters because the served image is multi-GB and deleting
packages needs a scope a local token usually lacks.

| Workflow | What it does | Inputs |
|----------|--------------|--------|
| `list-rpms` | **List the scratch tags**, one line per RPM with size, rendered into the run summary. Read-only — nothing is pulled or changed. Use it to decide what to prune without cloning. | `pattern` — only list names containing this; space-separate several to match **any** of them (`epics-base rtems`); blank = all. `sizes` — fetch the size column (default on; uncheck for a much faster listing). |
| `repo-usage` | **Space report:** per-package tag count + total size, biggest first, rendered into the run summary. The coarse view — which *package* is heavy, before `list-rpms` shows individual versions. Read-only. | none |
| `prune` | **Delete the named scratch tags**, then rebuild `:latest` (~20 min). Usually dispatched by `prune-pkg.sh`, but fine to run by hand. | `tags` — space-separated tags to DELETE, exactly as `list-rpms` prints them (the `rpm-` prefix is optional). An unknown name aborts the run before anything is deleted. `allow_shrink` — let the rebuild shrink the image past the anti-truncation guard (default `true`; that's what you want after a real prune). |
| `rebuild-latest` | **Rebuild + push `:latest`** purely from the scratch tags. This is the heal / force-rebuild button: if an RPM has a tag but is missing from the served image, run this. | `allow_shrink` — permit a smaller image (default `false`; set `true` only after tags were removed). `publish_tag` — publish under a different tag (default `latest`) to rehearse a packing change without touching `:latest`. |

Each workflow's own header comment carries the same explanation next to the code.

### Prune entirely from the browser

No clone required:

1. **Actions → repo-usage → Run workflow** — see which packages are heavy.
2. **Actions → list-rpms → Run workflow**, optionally with a `pattern` — the
   summary lists every matching RPM with its size.
3. **Actions → prune → Run workflow** — paste the names from step 2 into
   `tags`, space separated (the `rpm-` prefix is added for you if you leave it
   off). Leave `allow_shrink` at `true`. Name everything in one run: each run
   costs one `:latest` rebuild.

   A name that matches no tag aborts the run *before* any delete or rebuild, so
   a typo costs you nothing but a re-run.

The same warnings as the local path apply — see [Reclaim space](#reclaim-space-usage-report--prune)
below for the `[bundle]` caveat and the "you are the safety net" note.

## Compaction

`fast_publish.sh` adds **one layer per publish**. overlay2 stops working somewhere
around 128 layers, so at `MAX_LAYERS` (default 100) the script refuses the fast
path and falls back to a full `sync_repo.sh` rebuild, which flattens the image
back to ~43 layers. Starting from 43, that is roughly every 57 publishes.

Compaction is also **the only thing that reclaims space**. An incremental publish
can hide a file (an overlay whiteout) but never removes its bytes from the base
layers -- so RPMs whose tags were pruned keep occupying the image until a full
rebuild happens.

### How you will find out

The publish job prints a banner and raises a GitHub Actions **warning
annotation** on the run page ("rpm-repo compaction needed"), plus a summary
panel with these instructions. You do not have to be watching the logs.

### If the rebuild fails

The fallback is the pre-REL-5019 path: it needs **~40GB** of disk, and a 72GB
GitHub runner has ~43GB free after cleanup. Runner size is a coin flip, so the
job may die with:

    ERROR: ... /var/lib/buildkit/.../ingest/...: no space left on device

Run it by hand on a machine with real disk (a gem host):

    git clone https://github.com/gemini-rtsw/gemini-rtsw-repo.git
    cd gemini-rtsw-repo
    export GITHUB_TOKEN=<token with read:packages + write:packages>
    docker login ghcr.io
    ./sync_repo.sh          # ~50GB free, ~30 min

`sync_repo.sh` rebuilds `:latest` deterministically from the scratch tags, so
re-running it is always safe -- nothing is lost and the tags remain the source
of truth. Then re-run the failed CI job: it will find a compacted image and take
the fast path again.

You can also compact **early, on purpose** -- run `./sync_repo.sh` on a gem host
whenever convenient and the threshold never fires in CI.

## Common tasks

### Add / update a package manually

    ./upload-rpm.sh path/to/foo.rpm [path/to/foo-devel.rpm ...]

Pushes each RPM's scratch tag, then rebuilds `:latest`.

**Prefer `--tag-only` plus the Action.** Without it, `upload-rpm.sh` runs
`sync_repo.sh` locally, which pulls every `rpm-*` tag and the old `:latest` --
several GB, and painful on a slow or metered connection. `--tag-only` pushes
just your package (a `FROM scratch` image, so ~the size of the RPM) and skips
the rebuild entirely:

    ./upload-rpm.sh --tag-only a.rpm a-devel.rpm
    ./upload-rpm.sh --tag-only b.rpm

then **Actions → rebuild-latest → Run workflow**, which does the multi-GB
merge on a runner instead of your machine. Leave `allow_shrink` at `false`
when you are only adding packages.

Nothing is at risk while you wait: the tags are the source of truth, so an
uploaded package sits safely in its own tag and is picked up by the next
rebuild, whoever triggers it.

`./sync_repo.sh` locally does the same job, if your machine and connection can
take the image.

(Normally CI does this: build legs push tags with `--tag-only`, and a final
publish job runs `sync_repo.sh` once.)

### Get one RPM out of a scratch tag

Each RPM is stored as its own `FROM scratch` image holding just the file. There
is no shell in it, so `docker run ... bash` fails with
`exec: "bash": executable file not found` — that is expected, not a broken
image. Copy the file out instead:

    cid=$(docker create ghcr.io/gemini-rtsw/rpm-repo:rpm-<NVRA> /x)
    docker cp "$cid:/." .
    docker rm "$cid"

`cid` is just a shell variable holding the container ID that `docker create`
prints. `/x` is a placeholder command — `docker create` refuses an image with
no `CMD`, and nothing ever runs it.

**Finding the tag name.** `./list_rpms.sh <pattern>` prints the NVRA; the tag
is that with an `rpm-` prefix. So:

    $ ./list_rpms.sh vxworks
    gem-vxworks-tornado22-2.2-1.el9.noarch          1.7MB

gives the tag `rpm-gem-vxworks-tornado22-2.2-1.el9.noarch`, and the whole
sequence is:

    NAME=gem-vxworks-tornado22-2.2-1.el9.noarch      # copied from list_rpms.sh
    cid=$(docker create ghcr.io/gemini-rtsw/rpm-repo:rpm-$NAME /x)
    docker cp "$cid:/." .
    docker rm "$cid"
    rpm -qip $NAME.rpm                               # confirm what you got

Most of the time you do not need this: once the package is in `:latest` it is
reachable with plain `dnf` (see [Using the repository](#using-the-repository)).
Pulling a tag directly is for checking what a specific upload actually
contains.

### Heal / force-rebuild `:latest`

If an RPM is in a scratch tag but missing from `:latest`, just republish — no
package rebuild needed. Prefer the runner (the image is multi-GB):

**Actions → rebuild-latest → Run workflow.** (Or `./sync_repo.sh` locally if
your machine can handle the image.)

### Reclaim space: usage report + prune

The scratch tags accumulate every build forever, so the served image grows and
eventually strains runner disk. Below is the local flow; the same thing is
doable entirely from the browser — see
[Prune entirely from the browser](#prune-entirely-from-the-browser).

**1. See what's big:**

    ./repo-usage.sh

**2. List every version, one line each, with its size** (several names OK — a
tag matching any of them is listed):

    ./list_rpms.sh epics-base
    ./list_rpms.sh epics-base rtems

    epics-base-7.0.7-0.git.5fb1f41.el8.x86_64      528.0MB
    epics-base-7.0.7-0.git.f9e3717.el8.x86_64      528.0MB
    epics-base-el9                                 507.1MB  [bundle: holds several RPMs]

**3. Delete the ones you don't want, by name:**

    ./prune-pkg.sh epics-base-7.0.7-0.git.f9e3717.el8.x86_64
    ./prune-pkg.sh 'softTCS_mk-0.1-34.git.*'          # glob — QUOTE it

Name **every** tag you want gone in one run — the `prune` workflow deletes them
all, then rebuilds `:latest` once (~20 min). One tag at a time costs you a
rebuild each time. It deletes exactly what you name (a name matching nothing
aborts): type `DELETE`, then `y` to submit.

    ./prune-pkg.sh epics-base-el9 'epics-base-7.0.7-0.git.f9e3717*' rtems-el8

The deleting runs in CI because a local token can't delete packages (that needs
`delete:packages`). The image shrinks when the rebuild finishes.

> **You are the safety net.** There is no "is this pinned?" check — pins live
> across branches, release tags, and repos outside this org. Read the list;
> deletion is permanent and these RPMs are not all rebuildable.
>
> **Tags marked `[bundle]`** are leftovers from before the per-RPM migration and
> hold **several** RPMs each. If a bundle also holds an RPM you deleted, the
> rebuild restores it from there and nothing shrinks.

## How it works

**Every RPM is its own tag:** `ghcr.io/gemini-rtsw/rpm-repo:rpm-<NVRA>`, a tiny
`FROM scratch` image holding one `.rpm`. The tag key is the RPM's full identity
(Name-Version-Release-Arch = its filename), so a new version is a **new** tag —
tags ADD, never overwrite. These scratch tags are the single durable source of
truth for built and grandfathered RPMs alike.

`:latest` (the served nginx image) is a pure derived artifact, rebuilt from the
tags.

**Publishing is two steps:**

1. **Register (`upload-rpm.sh`)** — pack each RPM into a scratch image, push as
   `rpm-<NVRA>`. Unique key per artifact → no overwrite, no race. `--tag-only`
   stops here.
2. **Publish (`sync_repo.sh`)** — list every `rpm-*` tag, pull each (parallel),
   `createrepo_c`, bucket into stable layers, push `:latest`. It rebuilds
   **purely from the tag set** — no merge-pull of the old image, so no
   read-modify-write race; concurrent publishes converge.

### Why pure-from-tags

- **Any single RPM is retrievable** by pulling its `rpm-<NVRA>` tag — no need to
  pull the whole multi-GB image.
- **No read-modify-write, so no clobbering race** between concurrent publishes.
- The served image is reproducible at any time from the tags (which is why
  `sync_repo.sh` doubles as the heal command).

### Safety: never lose an RPM

The tags are the only source, so a missing tag means a missing RPM. Guards:

1. **Tag-pull completeness** — extracted RPM count is checked against the tag
   count; a failed pull aborts the publish rather than shipping an incomplete
   repo.
2. **Anti-truncation** — each publish records its RPM count in a tiny
   `rpm-count-*` marker tag; the next publish refuses to push a **smaller** repo
   unless `PRUNE_REBUILD=1` (set by the prune path for an intentional shrink).

### Bucketing

RPMs are distributed into a fixed number of buckets (`NUM_BUCKETS` in
`sync_repo.sh`, matching the `COPY` lines in `Dockerfile.rpm-repo`) so the image
stores them across many stable layers — unchanged buckets stay cached on
push/pull instead of moving one monolithic layer.

## Extra rules on a mirror host

A mirror host can add nginx `location` rules to the repo's server without a
new image: put them in `/etc/rpm-repo-mirror/nginx.d/*.conf` and run
`sudo systemctl restart rpm-repo-mirror`. They are included inside the repo's
`server` block (the image includes `/etc/nginx/rpm-repo.d/*.conf`, empty as
shipped).

They can never take the repo down. Before each start,
`/usr/libexec/rpm-repo-mirror/nginx-extras` tests them with `nginx -t` in the
same image; if nginx rejects them, or anything about the check goes wrong, the
repo starts without them and the journal says why
(`journalctl -u rpm-repo-mirror`). With no rules, the repo is served exactly
as before.

One rule ships as an example: `bootsmith-report.conf.example` in
`/usr/share/rpm-repo-mirror/nginx.d/`. On a host that also runs Bootsmith
(mkoswgdkr-lv1) it passes `POST /bootsmith/api/report` to Bootsmith on port
8080, so boot servers can report what they installed over the port they
already use for dnf. Only that URL and only POST; every other `/bootsmith/`
path is a 404.

## Requirements

- **Docker** + **GHCR login** (`docker login ghcr.io`). The utility scripts
  auto-resolve a token from the environment, the `gh` CLI, or the Docker login,
  so they work locally without extra setup.
- For **pruning**, the dispatching token also needs `workflow` scope (to fire
  the `prune` workflow); the actual delete + rebuild use the runner's
  `GITHUB_TOKEN`.
- None of the above is needed if you work from the **Actions** tab — the
  workflows carry their own credentials.

## GitHub package access

For other org repos to pull `ghcr.io/gemini-rtsw/rpm-repo` (e.g. in CI), grant
access at **github.com/orgs/gemini-rtsw/packages/container/rpm-repo/settings** →
**Manage Actions access**:

- **Read** — repos that only consume the served repo (`:latest`).
- **Write** — project repos whose CI publishes via `upload-rpm.sh` (push their
  `rpm-<NVRA>` tags and rebuild `:latest`).

Tag listing/pulling uses the workflow `GITHUB_TOKEN` — no PAT required in CI.
