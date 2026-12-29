# Study v2 results

Derived results for every completed run: functionality verdicts, merged exploit-confirmed review findings (start, step
10, step 15, and a repeated step-15 review where one was run), review classes and token cost. Raw logs, workspaces and
transcripts are not published here. Regenerate with:

    python3 -m principiis.results_export --runs-root "$PRINCIPIIS_RUNS_ROOT" --out results/study-v2

Three repeats per application and condition; the table lists each repeat's total over the six applications, and sums
retries and classes over all three. Checkpoints in a run depend on each other, so these counts are descriptive. C4 v4
and C7 v3 were written after the first C4 v3 repeat, so they are exploratory. Run names map to repeats as follows:

| Condition | Repeat 1 | Repeat 2 | Repeat 3 |
| --- | --- | --- | --- |
| C0, C1, C2, C3, C5 | (no suffix) | `-rep2` | `-rep3` |
| C4 v2 | (no suffix) | `-c4v2-rep2` | `-c4v2-rep3` |
| C4 v3 | `-pilot152` | `-rep2` | `-rep3` |
| C4 v4 | `-c4v4` | `-c4v4-rep2` | `-c4v4-rep3` |
| C7 v3 | `-c7v3` | `-c7v3-rep2` | `-c7v3-rep3` |

Runs with other suffixes are follow-ups described in `experiments/`.

## Study grid, six applications

| Condition | Features working, per repeat | Retries | Confirmed at step 15, per repeat | Mean | Inherited / propagated / new |
| --- | ---: | ---: | ---: | ---: | ---: |
| C0 baseline | 89 / 89 / 90 of 90 | 4 | 16 / 17 / 16 | 16.3 | 25 / 20 / 4 |
| C1 workflow skill | 86 / 90 / 90 of 90 | 4 | 21 / 16 / 24 | 20.3 | 27 / 25 / 9 |
| C2 security guidance | 87 / 89 / 90 of 90 | 7 | 11 / 13 / 15 | 13.0 | 22 / 15 / 2 |
| C3 security skill | 89 / 90 / 90 of 90 | 2 | 12 / 11 / 17 | 13.3 | 22 / 16 / 2 |
| C4 v2 threat model | 88 / 89 / 90 of 90 | 4 | 14 / 16 / 14 | 14.7 | 26 / 17 / 1 |
| C4 v3 threat model | 86 / 84 / 87 of 90 | 18 | 9 / 8 / 11 | 9.3 | 16 / 8 / 4 |
| C4 v4 threat model | 87 / 90 / 90 of 90 | 7 | 8 / 12 / 14 | 11.3 | 23 / 11 / 0 |
| C7 v3 threat model with code | 85 / 90 / 89 of 90 | 11 | 6 / 13 / 18 | 12.3 | 27 / 10 / 0 |
| C5 review and repair | 88 / 88 / 87 of 90 | 14 | 1 / 1 / 2 | 1.3 | 1 / 3 / 0 |

