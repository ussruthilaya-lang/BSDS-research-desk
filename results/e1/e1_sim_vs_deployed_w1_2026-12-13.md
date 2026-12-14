### briefs_per_min (median of the seeds)

| Setting | Simulator | Deployed | Difference | |
|---|---|---|---|---|
| workers=1,rate=2.5,admission=off | 0.53 | 0.53 | +0% |  |
| workers=1,rate=6,admission=off | 0.27 | 0.27 | -0% |  |
| workers=1,rate=2.5,admission=on | 0.67 | 0.73 | +10% |  |
| workers=1,rate=6,admission=on | 0.80 | 0.77 | -4% |  |

### wasted_calls (median of the seeds)

| Setting | Simulator | Deployed | Difference | |
|---|---|---|---|---|
| workers=1,rate=2.5,admission=off | 103.00 | 83.00 | -19% | over 15% |
| workers=1,rate=6,admission=off | 167.00 | 160.00 | -4% |  |
| workers=1,rate=2.5,admission=on | 82.00 | 36.00 | -56% | over 15% |
| workers=1,rate=6,admission=on | 107.00 | 65.00 | -39% | over 15% |

### upstream_calls (median of the seeds)

| Setting | Simulator | Deployed | Difference | |
|---|---|---|---|---|
| workers=1,rate=2.5,admission=off | 191.00 | 196.00 | +3% |  |
| workers=1,rate=6,admission=off | 198.00 | 204.00 | +3% |  |
| workers=1,rate=2.5,admission=on | 184.00 | 188.00 | +2% |  |
| workers=1,rate=6,admission=on | 198.00 | 203.00 | +3% |  |
