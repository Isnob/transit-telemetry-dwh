{% snapshot snap_route_headways_plan %}

{{
    config(
        target_schema='snapshots',
        unique_key='headway_plan_key',
        strategy='check',
        check_cols=[
            'scheduled_headway_sec',
        ],
        invalidate_hard_deletes=True,
    )
}}

SELECT
    city_id || ':' || route_id || ':' || CAST(direction_id AS VARCHAR) || ':' || service_id || ':' || start_time || ':' || end_time AS headway_plan_key,
    city_id,
    route_id,
    direction_id,
    service_id,
    start_time,
    end_time,
    scheduled_headway_sec
FROM {{ ref('route_headways_plan') }}

{% endsnapshot %}
