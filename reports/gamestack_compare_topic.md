### classify {"task": "topic", "n_classes": 4, "noise": 0.35} model=bow mode=full steps=80

| method | T | accuracy | Brier | NLL | ECE |
|---|---|---|---|---|---|
| untrained | 1.00 | 0.264 | 1.246 | 4.463 | 0.577 |
| untrained + temperature | 123.02 | 0.264 | 0.750 | 1.386 | 0.031 |
| supervised | 1.00 | 0.982 | 0.031 | 0.061 | 0.009 |
| supervised + temperature | 1.19 | 0.982 | 0.031 | 0.059 | 0.010 |
| rlcd | 1.00 | 0.970 | 0.043 | 0.083 | 0.021 |
| rlcd + temperature | 1.34 | 0.970 | 0.042 | 0.080 | 0.016 |
