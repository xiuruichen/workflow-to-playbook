# Importing CSV files: the details

Files separated by semicolons, tabs or bars are read as such, and a decimal comma (`0,5`) is read as 0.5 there. In a comma-separated file `0,5` is refused rather than guessed, and `1,234.5` is a thousands separator. A Weights & Biases export is fine: `_step` (or `_timestamp`) is the time when there is no plain time column, and `_runtime` and the like are ignored and named. Two columns that become the same readout name (`train/loss` and `train_loss`), a repeated column, or two runs that would be stored under one name (`a/b` and `a-b`) are refused with a message naming them. Identical rows inside one file are counted once.

Write numbers plainly (`0.5`, `1234`). Files with decimal commas or thousands separators are read when the meaning is certain and refused when it is not; the import summary says how they were read, so check it. Write a time zone in ISO times (`2026-01-05T10:00Z`) or leave it out everywhere; without one your computer's local time is assumed.

A percent sign is dropped (`96%` is 96). A cell that says `NaN` or `inf` is left out and counted in the summary.
