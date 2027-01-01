# Resource budget

Limits (enforced by the launcher, not measured values): 90 s runtime, 160 MB memory, 10% CPU, 4 tasks, Nice 19, idle IO, `jevlabs.slice`, started through the shared guard, network syscalls blocked, Landlock.

Measured here: the 50-test promotion suite (many full controller runs on real Fusion engines in temp homes) peaks at 51 MB resident on Linux Python 3.10 and takes about 13 s; a staged tick with no sources present completes immediately. A production tick has NOT been measured on the Ubuntu server's real databases; Codex should record it during the first transient run.
