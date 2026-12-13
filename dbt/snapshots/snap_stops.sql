{% snapshot snap_stops %}

{{
    config(
        target_schema='snapshots',
        unique_key='stop_key',
        strategy='check',
        check_cols=[
            'stop_code',
            'stop_name',
            'stop_lat',
            'stop_lon',
            'transport_type',
        ],
        invalidate_hard_deletes=True,
    )
}}

SELECT
    city_id || ':' || stop_id AS stop_key,
    city_id,
    stop_id,
    stop_code,
    stop_name,
    stop_lat,
    stop_lon,
    location_type,
    wheelchair_boarding,
    transport_type
FROM {{ source('gtfs_static', 'stops') }}

{% endsnapshot %}
