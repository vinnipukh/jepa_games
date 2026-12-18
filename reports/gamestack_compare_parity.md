### classify {"task":"parity","n_words":8} model=bow mode=full steps=80

| method | T | accuracy | Brier | NLL | ECE |
|---|---|---|---|---|---|
| untrained | 1.00 | 0.526 | 0.920 | 5.122 | 0.466 |
| untrained + temperature | 103.17 | 0.526 | 0.498 | 0.691 | 0.129 |
| supervised | 1.00 | 0.454 | 0.499 | 0.692 | 0.058 |
| supervised + temperature | 2.22 | 0.454 | 0.500 | 0.693 | 0.051 |
| rlcd | 1.00 | 0.454 | 0.540 | 0.739 | 0.460 |
| rlcd + temperature | 27.48 | 0.454 | 0.500 | 0.693 | 0.052 |
