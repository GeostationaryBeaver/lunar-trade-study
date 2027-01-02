# How the baseline moved

`simple_lunar_config.yaml` at each commit: 15 satellites, 1 lunar day, 200 s steps, no Monte Carlo. Commits not listed changed none of these values.

| Commit | u2u P50 (Mbps) | u2d P50 (Mbps) | DTE P50 (Mbps) | PNT P50 (m) | Wet mass (kg) | Launches |
|---|---|---|---|---|---|---|
| `1c3bfc3` start | 37,780.72 | 55,150.43 | 503.50 | 56.85 | 4,365 | 0.41 |
| `93a0cb3` dust removed | 37,784.22 | 55,154.06 | 503.50 | 56.85 | 4,365 | 0.41 |
| `87089f7` shared epoch and grid | 37,784.22 | 55,154.06 | 503.52 | 56.85 | 4,365 | 0.41 |
| `8b7a200` lunar axes | 37,756.36 | 55,126.23 | 503.52 | 55.84 | 4,365 | 0.41 |
| `8f58a45` PNT axes per user and step | 37,756.36 | 55,126.23 | 503.52 | 51.11 | 4,365 | 0.41 |
| `e1407b4` DTE range per satellite | 37,756.36 | 55,126.23 | 508.61 | 51.11 | 4,365 | 0.41 |
| `765a88b` rate caps | 1,000 | 1,000 | 508.61 | 51.11 | 4,365 | 0.41 |
| `018e384` 1 to 3 ISL terminals | 1,000 | 1,000 | 508.61 | 51.11 | 4,711 | 0.43 |
| `3ad20d6` NAIF's Moon GM | 1,000 | 1,000 | 508.61 | 51.09 | 4,711 | 0.43 |
| `79fd015` to `22a617b` held ISLs, new config format | 1,000 | 1,000 | 508.61 | 51.09 | 4,711 | 0.43 |
| `1fd0004` solar arrays resized | 1,000 | 1,000 | 508.61 | 51.09 | 4,559 | 0.42 |
| `1876655` 150 m/s, no insertion | 1,000 | 1,000 | 508.61 | 51.09 | 3,315 | 0.34 |
| `74ee85a` Earth terminals resized | 1,000 | 1,000 | 508.61 | 51.09 | 3,315 | 0.34 |
| `d174c94` users within 50 km | 1,000 | 1,000 | 508.61 | 67.44 | 3,315 | 0.34 |

The shares above threshold barely moved up to `22a617b`: u2u 89.7% to 89.6%, u2d 94.8%, DTE 100%, PNT 0%. Moving the users to within 50 km raised u2u and u2d to 100%; the other three changes listed after `22a617b` did not affect them. Taken alone, dropping insertion gives 3,425 kg and 0.35 launches.
