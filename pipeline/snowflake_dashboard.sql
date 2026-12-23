-- Run once after snowflake_setup.sql, when the pipeline has created its tables.
-- Snowflake reads the dashboard code straight from this public repository.

USE ROLE ACCOUNTADMIN;

CREATE API INTEGRATION IF NOT EXISTS STREAMWATCH_GITHUB
  API_PROVIDER = git_https_api
  API_ALLOWED_PREFIXES = ('https://github.com/FarzanKargozari/')
  ENABLED = TRUE;

GRANT USAGE ON INTEGRATION STREAMWATCH_GITHUB TO ROLE SYSADMIN;
GRANT CREATE GIT REPOSITORY, CREATE STREAMLIT ON SCHEMA STREAMWATCH.PUBLIC TO ROLE SYSADMIN;

-- SYSADMIN owns the app, so it does not run with full account rights
USE ROLE SYSADMIN;
USE SCHEMA STREAMWATCH.PUBLIC;

CREATE GIT REPOSITORY IF NOT EXISTS STREAMWATCH_REPO
  API_INTEGRATION = STREAMWATCH_GITHUB
  ORIGIN = 'https://github.com/FarzanKargozari/streamwatch-testing-ci.git';

-- To deploy a new version, run from here again
ALTER GIT REPOSITORY STREAMWATCH_REPO FETCH;

CREATE OR REPLACE STREAMLIT CAMERA_HEALTH
  FROM @STREAMWATCH_REPO/branches/main/pipeline/dashboard/
  MAIN_FILE = 'streamlit_app.py'
  QUERY_WAREHOUSE = STREAMWATCH_WH
  -- Not the container runtime: that starts a compute pool, which costs more and
  -- is not covered by the resource monitor
  RUNTIME_NAME = 'SYSTEM$WAREHOUSE_RUNTIME'
  TITLE = 'StreamWatch camera health';
