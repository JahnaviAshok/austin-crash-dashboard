-- A view is a saved query. The pipeline rebuilds this one after every successful load.
CREATE VIEW serious_crashes AS
SELECT *,
       CAST(strftime('%Y', crash_timestamp_ct) AS INTEGER) AS year,
       CASE WHEN death_cnt > 0 THEN 'Fatal' ELSE 'Serious injury' END AS severity
FROM crashes
WHERE death_cnt > 0 OR sus_serious_injry_cnt > 0
