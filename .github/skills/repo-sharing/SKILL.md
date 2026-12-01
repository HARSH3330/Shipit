---
name: repo-sharing
description: Where the ShipIt source of truth lives and how copies are shared with teammates. Use before pushing, sharing or changing remotes.
---

# Repo sharing rules

- **Original (source of truth):** `github.com/harsh-shah_signify/shipit` (private, enterprise-managed account). ALL updates, fixes and commits are made here first.
- **Shared copy:** any copy given to teammates is a derived snapshot, never the working repo. Update it from the original; never make changes only in the copy.
- **Constraints:** Enterprise Managed Users cannot create public repos (`createRepository` is refused), and a repo cannot be transferred outside the enterprise. `internal` visibility needs an org inside the enterprise.
- **Ways to share:** add teammates (same enterprise) as collaborators on the original, or create the copy in an enterprise org as `internal`, or hand over a `git bundle`/zip of a tagged commit.
- **Rollback:** tag `checkpoint-1100` marks the first backed-up MVP. Commit after every fix.
- Never push to `main` of target demo repos; never share `.env*`, tokens or secrets.
