"""Running the pilot in Databricks. See docs/platform/PHASE2_DATABRICKS_PLAN.md.

launch.py is the ONLY part of the platform that uses the network, and only when told to with
--yes-use-databricks. job.py runs inside Databricks. It has run the pilot there; larger sizes have not run.
"""

CATALOG = "aml_platform_dev"
# Written on the catalog this code creates. A catalog without it belongs to someone else and is never touched.
MARKER = "aml_platform pilot catalog, created by aml_platform/cloud"
VOLUMES = {"landing": "files", "eval": "generator_files"}  # schema -> volume
