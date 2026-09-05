# 004: Branch per phase workflow

**Status:** Accepted, 2026-12-01

## Problem

The project is built in 11 phases, each reviewed before the next starts. The git history must show that progression clearly, since recruiters read it.

## Options

1. **Commit straight to main.** Fast. No review point, and a half done phase sits on main.
2. **One branch per phase**, merged into main after review.
3. **One branch per ticket.** Finest grain, but 25 branches is heavy for one developer.

## Decision

Option 2. Each phase lives on a branch named `phase-N-short-name`. When the phase passes tests and the owner says "next", it merges into main with a merge commit, so the phase boundary stays visible in history. The repo has no remote for now. Pushing to GitHub later keeps every branch and commit.

## Tradeoffs

- **Gain:** main always holds reviewed, passing work.
- **Gain:** `git log --first-parent main` reads as a list of phases.
- **Cost:** Merge commits make the full graph busier than a rebase workflow.
- **Cost:** No pull request record until the repo is on GitHub.
- **Revisit when:** more than one person contributes. Then switch to a branch per ticket with pull requests.
