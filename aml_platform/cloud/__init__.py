"""Running the platform's data tests in Databricks. See docs/platform/NORMAL_DATABRICKS_PLAN.md.

launch.py is the ONLY part of the platform that uses the network, and only when told to with
--yes-use-databricks. job.py runs inside Databricks. Which steps have really run there is recorded in
docs/platform/NORMAL_DATABRICKS_PLAN.md.
"""

# Catalogs of earlier tests. They are kept and never used again: nothing here may write to them.
# The first pilot (D-073), then the two speed-test catalogs, whose data came from earlier code (D-087).
RETIRED_CATALOGS = ("aml_platform_dev", "aml_platform_dev2_parts", "aml_platform_dev2_whole")

# The one dataset of the normal-data test: half-size normal parts, so two make one normal part.
DATASETS = {"normal": {"catalog": "aml_platform_dev3_normal", "recipe": "normal-half"}}
# step -> the dataset it works on, how many parts it must then have, and the step needed first.
STEPS = {
    "normal1": {"dataset": "normal", "parts": 1, "after": None},
    "normal2": {"dataset": "normal", "parts": 2, "after": "normal1"},
    "normal3": {"dataset": "normal", "parts": 3, "after": "normal2"},
}
# The largest dataset any step may make: 120,000 payments, 1.2% of the target. A larger one needs a
# new decision (D-087, D-088).
LARGEST_APPROVED_CUSTOMERS = 6000
# Written on every catalog this code creates. A catalog without it belongs to someone else.
MARKER = "aml_platform pilot catalog, created by aml_platform/cloud"
VOLUMES = {"landing": "files", "eval": "generator_files"}  # schema -> volume
