-- Four questions to practice explaining. Run them with:  python ask.py

-- 1. Are serious crashes falling? Same dates in every year, so a part year is compared fairly.
SELECT year, COUNT(*) AS serious_crashes, SUM(death_cnt) AS people_killed
FROM serious_crashes
WHERE strftime('%m-%d', crash_timestamp_ct) <= (SELECT strftime('%m-%d', MAX(crash_timestamp_ct)) FROM crashes)
GROUP BY year
ORDER BY year;

-- 2. Which places have the most serious crashes?
SELECT location_id, MIN(address_display) AS example_address, COUNT(*) AS serious_crashes, SUM(death_cnt) AS people_killed
FROM serious_crashes
WHERE location_id IS NOT NULL
GROUP BY location_id
HAVING COUNT(*) >= 5
ORDER BY serious_crashes DESC, people_killed DESC
LIMIT 10;

-- 3. At what time of day are crashes worst? Compares serious crashes with all crashes.
SELECT hour / 3 * 3 AS from_hour, COUNT(*) AS all_crashes, SUM(is_serious) AS serious_crashes,
       ROUND(100.0 * SUM(is_serious) / COUNT(*), 1) AS serious_per_100
FROM (SELECT CAST(strftime('%H', crash_timestamp_ct) AS INTEGER) AS hour,
             death_cnt > 0 OR sus_serious_injry_cnt > 0 AS is_serious
      FROM crashes)
GROUP BY from_hour
ORDER BY from_hour;

-- 4. Did the last loads work?
SELECT * FROM load_log ORDER BY run_at DESC LIMIT 5;
