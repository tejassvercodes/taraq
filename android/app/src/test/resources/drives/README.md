# Real drives

There are no real drives here yet. Every result in [location-evaluation.md](../../../../../../docs/location-evaluation.md) comes from made-up traces.

To add one:

1. A passenger, never the driver, records a GPS log on NH-16 near Manguli with any app that exports time, latitude, longitude and accuracy.
2. Cut off the first and last kilometre, so the file does not show where anyone lives.
3. Save it as `2027-01-10-cuttack-bound-1.csv` with the columns `ms,lat,lon,accuracy`, where `ms` starts at 0.
4. Write the road and direction that were really driven in the first line, like this: `# NH-16, towards Cuttack`.

Say how many drives there are and report every result, including the wrong ones.
