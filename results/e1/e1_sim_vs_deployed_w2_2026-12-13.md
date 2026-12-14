### briefs_per_min (median of the seeds)

| Setting | Simulator | Deployed | Difference | |
|---|---|---|---|---|
| workers=2,rate=2.5,admission=off | 1.03 | 1.00 | -3% |  |
| workers=2,rate=6,admission=off | 0.37 | 0.43 | +18% | over 15% |
| workers=2,rate=2.5,admission=on | 1.17 | 1.20 | +3% |  |
| workers=2,rate=6,admission=on | 1.07 | 1.13 | +6% |  |

### wasted_calls (median of the seeds)

| Setting | Simulator | Deployed | Difference | |
|---|---|---|---|---|
| workers=2,rate=2.5,admission=off | 174.00 | 126.00 | -28% | over 15% |
| workers=2,rate=6,admission=off | 327.00 | 307.00 | -6% |  |
| workers=2,rate=2.5,admission=on | 114.00 | 66.00 | -42% | over 15% |
| workers=2,rate=6,admission=on | 234.00 | 144.00 | -38% | over 15% |

### upstream_calls (median of the seeds)

| Setting | Simulator | Deployed | Difference | |
|---|---|---|---|---|
| workers=2,rate=2.5,admission=off | 375.00 | 383.00 | +2% |  |
| workers=2,rate=6,admission=off | 396.00 | 408.00 | +3% |  |
| workers=2,rate=2.5,admission=on | 364.00 | 369.00 | +1% |  |
| workers=2,rate=6,admission=on | 396.00 | 408.00 | +3% |  |
