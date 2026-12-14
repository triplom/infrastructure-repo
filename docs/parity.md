# Parity between the two scenario repositories

The experiment compares two repositories that must differ only in **who applies the desired state** (constitution principle II). Everything else, the applications, images, overlays, pins, scripts and tests, is kept identical and the identity is checked, not assumed.

## The list and the check
- `scripts/parity-files.txt` (the same file in both repositories) lists what must be identical. One entry per line: a file, a directory with a trailing `/` (every file below it, on both sides), or a directory with a leading `~` (see below).
- `scripts/parity-check.sh --other <the other repository>` compares the two checkouts by SHA-256 and prints one `DIFF <path> <reason>` per difference (`content differs`, `missing here`, `missing in the other repository`); exit 0 if there is none, 1 otherwise.
- `scripts/parity-check.sh --self-test` proves the check itself: identical copies pass; a changed, a missing and an extra file are reported; and the cases of the tag mask below. CI runs the self-test (a CI job sees one repository only); the comparison of the two repositories runs on the host, in the evidence runs and in the validation matrix (spec 013).

## The one thing that may differ: image tags
An entry `~apps/app1/` means: every file below the directory, byte for byte, **except that in a `kustomization.yaml` the value of every `newTag:` line is masked**. A tag is the release that an environment currently runs (what a promotion changes), i.e. state, not definition; the two repositories may promote at different times. The line itself, the image name, the namespace, the patches and every other file are still compared: a different namespace, patch, port or extra file is a difference, and the self-test shows it (and shows that breaking the mask is caught).

The applications under parity are `apps/app1`, `apps/app2` and `apps/php-web-app`; the monitoring components are not applications of the experiment and have their own specs.

## Adding a shared file
Append it to `scripts/parity-files.txt` in both repositories in the same change (a small pull request in each, as for the gate runner and the promotion script). A shared file edited in one repository only fails the next comparison.
