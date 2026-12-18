### classify {"task": "topic", "n_classes": 4, "noise": 0.35} model=encoder_head mode=head_only steps=150

| method | T | accuracy | Brier | NLL | ECE |
|---|---|---|---|---|---|
| untrained | 1.00 | 0.386 | 0.742 | 1.370 | 0.110 |
| untrained + temperature | 0.41 | 0.386 | 0.736 | 1.357 | 0.099 |
| supervised | 1.00 | 0.974 | 0.036 | 0.084 | 0.015 |
| supervised + temperature | 1.13 | 0.974 | 0.037 | 0.084 | 0.017 |
| rlcd | 1.00 | 0.974 | 0.042 | 0.102 | 0.016 |
| rlcd + temperature | 0.95 | 0.974 | 0.042 | 0.106 | 0.016 |
