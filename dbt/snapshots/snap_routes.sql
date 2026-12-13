{% snapshot snap_routes %}

{{
    config(
        target_schema='snapshots',
        unique_key='route_key',
        strategy='check',
        check_cols=[
            'route_short_name',
            'route_long_name',
            'route_type',
            'transport_type',
            'circular',
            'urban',
            'night',
        ],
        invalidate_hard_deletes=True,
    )
}}

SELECT
    city_id || ':' || route_id AS route_key,
    city_id,
    route_id,
    agency_id,
    route_short_name,
    route_long_name,
    route_type,
    transport_type,
    circular,
    urban,
    night
FROM {{ source('gtfs_static', 'routes') }}

{% endsnapshot %}
