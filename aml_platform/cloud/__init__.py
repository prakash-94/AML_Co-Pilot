"""Running the platform's data tests in Databricks. See docs/platform/SPEED_AND_PARTS_PLAN.md.

launch.py is the ONLY part of the platform that uses the network, and only when told to with
--yes-use-databricks. job.py runs inside Databricks. The first pilot ran there (catalog
aml_platform_dev); the faster version here has not run in Databricks yet.
"""

# The first pilot's catalog. It is kept and never used again (D-073): nothing here may write to it.
RETIRED_CATALOGS = ("aml_platform_dev",)

# The two datasets of the speed test. Each has a catalog of its own: they share a seed, so their ids
# would collide in shared tables (D-078).
DATASETS = {
    "parts": {"catalog": "aml_platform_dev2_parts", "recipe": "half"},  # grows from 1 part to 7
    "whole": {"catalog": "aml_platform_dev2_whole", "recipe": "pilot"},  # one part, pilot size
}
# step -> the dataset it works on, how many parts it must then have, and the step needed first.
# Only "grow" goes beyond the pilot: 7 half-size parts are 3,500 customers and 104,147 rows, the
# owner's target of about 100,000 rows (D-079). Going further needs a new decision.
STEPS = {
    "part1": {"dataset": "parts", "parts": 1, "after": None},
    "part2": {"dataset": "parts", "parts": 2, "after": "part1"},
    "whole": {"dataset": "whole", "parts": 1, "after": None},
    "grow": {"dataset": "parts", "parts": 7, "after": "part2"},
}
# Written on every catalog this code creates. A catalog without it belongs to someone else.
MARKER = "aml_platform pilot catalog, created by aml_platform/cloud"
VOLUMES = {"landing": "files", "eval": "generator_files"}  # schema -> volume
