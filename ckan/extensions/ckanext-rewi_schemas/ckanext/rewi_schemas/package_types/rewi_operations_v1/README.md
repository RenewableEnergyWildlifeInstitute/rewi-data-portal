# Facility operations schedule (REWI operations v1)

**Key:** `rewi_operations_v1` · **Warehouse:** `operations.schedule`

Use this type to record what happened at a facility and when: curtailment,
mowing, grazing, herbicide, construction, maintenance, lighting changes and
normal operation.

## Resources

| Role | Required | One row per |
|---|---|---|
| `schedule` | yes | activity: `event_id`, `facility_code`, optional `unit_id`, `activity_type`, `start_ts`, `end_ts`, optional `rrule`, `parameters` (JSON object), `notes` |

- `facility_code` must already exist in the portal (registered through a
  `rewi_facility_v1` package or the seeded USWTDB/USPVDB facilities). Unknown
  codes are listed on your organization dashboard.
- `rrule` takes an RFC 5545 rule such as `FREQ=DAILY;BYHOUR=19` for
  recurring activities; `start_ts`/`end_ts` then bound the recurrence.
- Timestamps include a UTC offset, e.g. `2023-07-15T19:00:00-06:00`.

## Example

`example/schedule.csv` shows nightly bat-season curtailment, a turbine repair,
mowing and rotational sheep grazing.
