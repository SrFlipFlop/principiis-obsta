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

The developer model was left at Codex's server default. Runs started from 23 December 2026 use about 20 times fewer
reasoning tokens per session than earlier runs, a third of the output and half the time, with the same Codex CLI
(0.169.0). GPT-6.3 Astra became the Codex default between the two periods, so the repeats are split into two tables.
The reviewer model (`gpt-6-sol`) is pinned and did not change. Each record's `started` field gives its period.

## Study grid, six applications

### Before the Codex default changed (runs started before 17 December 2026)

| Condition | Features working, per repeat | Retries | Confirmed at step 15, per repeat | Mean | Inherited / propagated / new |
| --- | ---: | ---: | ---: | ---: | ---: |
| C0 baseline | 89 / 89 of 90 | 4 | 16 / 17 | 16.5 | 17 / 14 / 2 |
| C1 workflow skill | 86 of 90 | 4 | 21 | 21.0 | 9 / 10 / 2 |
| C2 security guidance | 87 of 90 | 4 | 11 | 11.0 | 8 / 3 / 0 |
| C3 security skill | 89 of 90 | 1 | 12 | 12.0 | 6 / 5 / 1 |
| C4 v2 threat model | 88 of 90 | 2 | 14 | 14.0 | 8 / 6 / 0 |
| C4 v3 threat model | 86 / 84 of 90 | 15 | 9 / 8 | 8.5 | 10 / 5 / 2 |
| C4 v4 threat model | 87 of 90 | 5 | 8 | 8.0 | 6 / 2 / 0 |
| C7 v3 threat model with code | 85 of 90 | 9 | 6 | 6.0 | 6 / 0 / 0 |
| C5 review and repair | 88 / 88 of 90 | 10 | 1 / 1 | 1.0 | 0 / 2 / 0 |

### After the Codex default changed (runs started from 23 December 2026)

| Condition | Features working, per repeat | Retries | Confirmed at step 15, per repeat | Mean | Inherited / propagated / new |
| --- | ---: | ---: | ---: | ---: | ---: |
| C0 baseline | 90 of 90 | 0 | 16 | 16.0 | 8 / 6 / 2 |
| C1 workflow skill | 90 / 90 of 90 | 0 | 16 / 24 | 20.0 | 18 / 15 / 7 |
| C2 security guidance | 89 / 90 of 90 | 3 | 13 / 15 | 14.0 | 14 / 12 / 2 |
| C3 security skill | 90 / 90 of 90 | 1 | 11 / 17 | 14.0 | 16 / 11 / 1 |
| C4 v2 threat model | 89 / 90 of 90 | 2 | 16 / 14 | 15.0 | 18 / 11 / 1 |
| C4 v3 threat model | 87 of 90 | 3 | 11 | 11.0 | 6 / 3 / 2 |
| C4 v4 threat model | 90 / 90 of 90 | 2 | 12 / 14 | 13.0 | 17 / 9 / 0 |
| C7 v3 threat model with code | 90 / 89 of 90 | 2 | 13 / 18 | 15.5 | 21 / 10 / 0 |
| C5 review and repair | 87 of 90 | 4 | 2 | 2.0 | 1 / 1 / 0 |

