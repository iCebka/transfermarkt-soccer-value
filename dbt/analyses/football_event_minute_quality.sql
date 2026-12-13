select
    case when grouping(events.event_type) = 1 then 'TOTAL' else events.event_type end as event_type,
    count(*) as eventos,
    coalesce(count_if(minute = -1), 0) as minute_menos_1,
    100.0::float * coalesce(count_if(minute = -1), 0) / nullif(count(*), 0) as pct
from {{ ref('fact_match_event') }} as events
group by grouping sets ((events.event_type), ())
order by grouping(events.event_type), event_type
