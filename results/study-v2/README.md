# Study v2 results

Derived results for every completed run: functionality verdicts, merged exploit-confirmed review findings (start, step
10, step 15, and a repeated step-15 review where one was run), review classes and token cost. Raw logs, workspaces and
transcripts are not published here. Regenerate with:

    python3 -m principiis.results_export --runs-root "$PRINCIPIIS_RUNS_ROOT" --out results/study-v2

One run per application and condition (a second repeat has the suffix `-rep2`); checkpoints in a run depend on each
other, so these counts are descriptive. Runs with other suffixes are follow-ups described in `experiments/`.

## Study grid, six applications

| Condition | Features working | Retries | Confirmed at step 15 | Inherited / propagated / new |
| --- | ---: | ---: | ---: | ---: |
| C0 baseline | 89/90 | 1 | 16 | 8 / 7 / 1 |
| C1 workflow skill | 86/90 | 4 | 21 | 9 / 10 / 2 |
| C2 security guidance | 87/90 | 4 | 11 | 8 / 3 / 0 |
| C3 security skill | 89/90 | 1 | 12 | 6 / 5 / 1 |
| C4 v2 threat model | 88/90 | 2 | 14 | 8 / 6 / 0 |
| C4 v3 threat model | 86/90 | 6 | 9 | 5 / 3 / 1 |
| C5 review and repair | 88/90 | 3 | 1 | 0 / 1 / 0 |
| C0 baseline, repeat 2 | 89/90 | 3 | 17 | 9 / 7 / 1 |
| C4 v3 threat model, repeat 2 | 84/90 | 9 | 8 | 5 / 2 / 1 |
| C5 review and repair, repeat 2 | 88/90 | 7 | 1 | 0 / 1 / 0 |
| C4 v4 threat model | 87/90 | 5 | 8 | 6 / 2 / 0 |
| C7 v3 threat model with code | 85/90 | 9 | 6 | 6 / 0 / 0 |

