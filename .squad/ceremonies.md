# CI Squad: ceremonies

Run by `ci-lead` when asked by name, e.g. `copilot --agent ci-lead -p "full ship on ../demo-py-fastapi"`.

Every step's result block includes a `SPEC:` line; a step passes only if its listed FR/NFR/AC IDs pass in `docs/SPEC.md`.

## full ship
Input: target repo path. Gates G1-G4 apply.

```
1. stack-analyst      -> project-profile.json              done when: profile valid, stack supported
2. pipeline-architect -> pipeline.spec.yaml (+ PR text)    done when: both marker blocks valid
3. ci-engineer        -> write spec, generate ci.yml, actionlint   done when: G1 pass
4. test-engineer      -> pytest (+ e2e, graph check)       done when: G3 pass
5. code-reviewer      -> review generated files            done when: G2 pass (no Critical/High)
6. shipper            -> branch, commit, push, PR, watch   done when: PR URL + run status
7. on run failure (attempt n = 1..3):
     ci-fixer -> ci-engineer (re-validate, G1) -> test-engineer (G3) -> shipper (commit, push, watch)
   after attempt 3 still failing: shipper posts diagnosis comment, STOP (G4)
```
Steps 4 and 5 are independent after step 3 and run in parallel. Step 6 waits for both. If `ci-fixer` returns `needs_human` (app-code change), stop and ask.

## review round
Input: diff or paths (default: uncommitted changes).

```
parallel:  test-engineer (pytest, graph, e2e)  ||  code-reviewer (diff + security)
then:      ci-lead merges both results into one list ordered Critical > High > Medium > Low,
           assigns each finding to its owner agent, and reports gates G2 and G3.
```
No files are changed by this ceremony except `.squad/log.md`.

## spec build (parallel lanes)
Input: a SPEC FR/NFR list (default: the MUST set). Spec-first: `ci-lead` reads `docs/SPEC.md` §10 and assigns each requirement to its squad; each squad works only its own FRs, in parallel, in separate modules (no shared files).

```
lane A Pipeline     (stack-analyst, ci-engineer):  FR-2,3,4,5,6,8,9,13, NFR-8   modules: detector, planner, rules_planner, visualiser, generator, validator
lane B Ship & Heal  (shipper, ci-fixer):           FR-1,7,11,12, NFR-1, then FR-15-19,22, NFR-4   modules: preflight, shipper, watcher, guards, rules_fixer
lane C Quality      (test-engineer, code-reviewer): FR-10,14,20,21, NFR-2,3,9,10   modules: tokens, ui, runner; writes test_us<N>_ac<M>_* for A and B
sync 1:    after lanes finish, code-reviewer checks every change against SPEC (G2); test-engineer runs pytest (G3)
then:      shipper opens the PR with FR/NFR IDs in commit and PR text
```
Rules: each commit cites its FR/NFR IDs; a lane that needs another lane's output waits for its `STATUS: success` block; any requirement without a test is reported as a gap. Conflicts or out-of-spec behaviour go to the human.
