"""
DHIS2 (Kenya Ministry of Health) ingestion client.

Pulls outpatient malaria case counts and cholera notifications for
Kilifi County facilities from https://hiskenya.org.

Requires DHIS2_USERNAME, DHIS2_PASSWORD, DHIS2_KILIFI_ORG_UNIT env vars.
"""

# TODO: implement DHIS2 analytics API calls and upsert into disease_cases
