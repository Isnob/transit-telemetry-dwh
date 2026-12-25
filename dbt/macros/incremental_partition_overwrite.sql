{# Вспомогательные макросы для инкрементальной пересборки mart_headways по партициям (city_id, service_date) #}

{% macro get_mart_headways_lookback_days() %}
    {%- set raw = var('mart_headways_lookback_days', 1) -%}
    {%- if raw is sameas true or raw is sameas false or raw is none -%}
        {%- do exceptions.raise_compiler_error("mart_headways_lookback_days must be a non-negative integer, got " ~ raw) -%}
    {%- elif raw is integer -%}
        {%- set val = raw -%}
    {%- elif raw is string and (raw | trim) | length > 0 and (raw | trim) == ((raw | trim) | int(-1) | string) -%}
        {%- set val = (raw | trim) | int -%}
    {%- else -%}
        {%- do exceptions.raise_compiler_error("mart_headways_lookback_days must be a non-negative integer, got " ~ raw) -%}
    {%- endif -%}
    {%- if val < 0 -%}
        {%- do exceptions.raise_compiler_error("mart_headways_lookback_days must be >= 0, got " ~ val) -%}
    {%- endif -%}
    {{ return(val) }}
{% endmacro %}


{% macro get_mart_headways_watermarks(relation, lookback_days) %}
    {%- set watermarks = [] -%}
    {%- if execute -%}
        {%- set watermark_sql -%}
            SELECT
                city_id,
                CAST(date_add('day', -{{ lookback_days }}, CAST(MAX(service_date) AS DATE)) AS VARCHAR) AS recompute_from_service_date,
                CAST(date_add('day', -{{ lookback_days + 1 }}, CAST(MAX(service_date) AS DATE)) AS VARCHAR) AS read_from_utc_dt
            FROM {{ relation }}
            WHERE city_id IS NOT NULL
              AND service_date IS NOT NULL
            GROUP BY city_id
            ORDER BY city_id
        {%- endset -%}
        {%- set watermark_res = run_query(watermark_sql) -%}
        {%- if watermark_res is not none -%}
            {%- for row in watermark_res.rows -%}
                {%- if row[0] is not none and row[1] is not none and row[2] is not none -%}
                    {%- do watermarks.append({
                        'city_id': (row[0] | string) | replace("'", "''"),
                        'recompute_from_service_date': (row[1] | string) | replace("'", "''"),
                        'read_from_utc_dt': (row[2] | string) | replace("'", "''"),
                    }) -%}
                {%- endif -%}
            {%- endfor -%}
        {%- endif -%}
    {%- endif -%}
    {{ return(watermarks) }}
{% endmacro %}


{% macro get_incremental_partition_overwrite_sql(arg_dict) %}
    {#
      Статический partition-level DELETE + INSERT для Iceberg (Trino 468):
      - На партиционированной таблице (city_id, service_date) Trino выполняет мгновенный metadata-only delete
        без создания Iceberg position-delete файлов и без сканирования старых партиций.
      - В отличие от delete+insert (WHERE EXISTS), корректно удаляет даты в окне пересчёта, даже если
        за эту дату в новом прогоне не осталось ни одной строки (нет ghost-строк).
      - Временная таблица tmp уже материализована до этого шага, поэтому при OOM/ошибке SELECT целевая таблица не трогается.
    #}
    {%- set target = arg_dict['target_relation'] -%}
    {%- set source = arg_dict['temp_relation'] -%}
    {%- set unique_key = arg_dict['unique_key'] -%}
    {%- set dest_columns = arg_dict['dest_columns'] -%}
    {%- set dest_cols_csv = get_quoted_csv(dest_columns | map(attribute='name')) -%}

    {%- if unique_key != ['city_id', 'service_date'] -%}
        {%- do exceptions.raise_compiler_error("partition_overwrite strategy requires unique_key=['city_id', 'service_date'], got " ~ unique_key) -%}
    {%- endif -%}

    {%- set lookback_days = get_mart_headways_lookback_days() -%}
    {%- set watermarks = get_mart_headways_watermarks(target, lookback_days) -%}

    {% if watermarks %}
    delete from {{ target }}
    where (
        {% for wm in watermarks %}
        (city_id = '{{ wm.city_id }}' and service_date >= '{{ wm.recompute_from_service_date }}')
        {%- if not loop.last %} or {% endif -%}
        {% endfor %}
    );
    {% endif %}

    insert into {{ target }} ({{ dest_cols_csv }})
    (
        select {{ dest_cols_csv }}
        from {{ source }}
    )
{% endmacro %}
