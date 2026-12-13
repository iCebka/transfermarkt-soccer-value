{% set grains = [
    ('appearances', ['appearance_id'], ['appearance_id', 'game_id', 'player_id'], 'minutes_played'),
    ('club_games', ['game_id', 'club_id'], ['game_id', 'club_id'], 'is_win'),
    ('clubs', ['club_id'], ['club_id'], 'total_market_value'),
    ('competitions', ['competition_id'], ['competition_id'], 'country_name'),
    ('countries', ['country_id'], ['country_id'], 'country_code'),
    ('game_events', ['game_event_id'], ['game_event_id', 'game_id'], 'player_id'),
    ('game_lineups', ['game_lineups_id'], ['game_lineups_id', 'game_id', 'player_id', 'club_id'], 'team_captain'),
    ('games', ['game_id'], ['game_id', 'competition_id', 'home_club_id', 'away_club_id'], 'attendance'),
    ('national_teams', ['national_team_id'], ['national_team_id', 'country_id'], 'last_season'),
    ('player_valuations', ['player_id', 'date'], ['player_id', 'date'], 'current_club_id'),
    ('players', ['player_id'], ['player_id'], 'date_of_birth'),
    ('transfers', ['player_id', 'transfer_date', 'from_club_id', 'to_club_id'],
        ['player_id', 'transfer_date'], 'transfer_fee')
] %}
{% set source_checks = [
    ('appearances', 'minutes_played', 'number(38,0)', 'raw_value >= 0'),
    ('games', 'date', 'date', 'raw_value is not null'),
    ('player_valuations', 'market_value_in_eur', 'number(18,2)', 'raw_value >= 0'),
    ('transfers', 'transfer_fee', 'number(18,2)', 'raw_value >= 0')
] %}

with fixture_dates as (
    {% for asset in ['appearances', 'game_events', 'game_lineups'] %}
    select 'silver.{{ asset }}' as relation_name, a.date as source_date, g.date as game_date,
           g.game_id is null as orphan
    from {{ ref(asset) }} a
    left join {{ ref('games') }} g on a.game_id = g.game_id
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),
{% for model, field, sql_type, supported in source_checks %}
{{ model }}_raw as (
    select _source_file, _source_row_number, _ingested_at,
           try_cast(nullif(trim({{ field }}), '') as {{ sql_type }}) as raw_value
    from {{ source('bronze', model) }}
    qualify count(*) over (partition by _source_file, _source_row_number, _ingested_at) = 1
),
{{ model }}_comparison as (
    select s.{{ field }} as silver_value, b.raw_value, b._source_row_number is not null as traced
    from {{ ref(model) }} s
    left join {{ model }}_raw b using (_source_file, _source_row_number, _ingested_at)
),
{% endfor %}
checks as (
    {% for layer in ['bronze', 'silver'] %}
    {% for model, keys, required, relevant in grains %}
    select 'completitud' as dimension, '{{ layer }}.{{ model }}' as relation_name,
           'llave obligatoria ausente' as check_name,
           count_if(
               {% for column in required %}
               {% if layer == 'bronze' %}nullif(trim({{ column }}), ''){% else %}{{ column }}{% endif %} is null
               {% if not loop.last %} or {% endif %}
               {% endfor %}
               {% if model == 'transfers' %}
               or ({% if layer == 'bronze' %}
                   nullif(trim(from_club_id), '') is null and nullif(trim(to_club_id), '') is null
                   {% else %}from_club_id is null and to_club_id is null{% endif %})
               {% endif %}
           ) as affected, count(*) as denominator
    from {% if layer == 'bronze' %}{{ source('bronze', model) }}{% else %}{{ ref(model) }}{% endif %}
    union all
    {% endfor %}
    {% endfor %}
    {% for model, keys, required, relevant in grains %}
    select 'completitud', 'silver.{{ model }}', '{{ relevant }} ausente',
           count_if({{ relevant }} is null), count(*)
    from {{ ref(model) }}
    union all
    select 'consistencia', 'silver.{{ model }}', 'filas con clave natural repetida',
           coalesce(sum(iff(group_size > 1, group_size, 0)), 0), coalesce(sum(group_size), 0)
    from (
        select count(*) as group_size from {{ ref(model) }} group by {{ keys | join(', ') }}
    ) grouped_keys
    union all
    {% endfor %}
    {% for model, field, sql_type, supported in source_checks %}
    select 'consistencia', 'silver.{{ model }}', 'fila sin linaje Bronze único',
           count_if(not traced), count(*)
    from {{ model }}_comparison
    union all
    select 'precision', 'silver.{{ model }}', '{{ field }} distinto de Bronze',
           count_if(silver_value is distinct from raw_value), count(*)
    from {{ model }}_comparison
    where traced and ({{ supported }})
    union all
    {% endfor %}
    select 'precision', 'silver.club_games', 'victoria distinta del marcador',
           count_if(is_win <> (own_goals > opponent_goals)), count(*)
    from {{ ref('club_games') }}
    where is_win is not null and own_goals is not null and opponent_goals is not null
    union all
    select 'consistencia', relation_name, 'fila sin partido de referencia', count_if(orphan), count(*)
    from fixture_dates group by relation_name
    union all
    select 'consistencia', relation_name, 'fecha distinta del partido', count_if(source_date <> game_date), count(*)
    from fixture_dates where source_date is not null and game_date is not null
    group by relation_name
    union all
    select 'consistencia', 'gold.fact_player_match', 'competición fuera de la dimensión',
           count_if(c.competition_id is null), count(*)
    from {{ ref('fact_player_match') }} m
    left join {{ ref('dim_competition') }} c on m.competition_id = c.competition_id
    where m.competition_id is not null
    union all
    select 'validez', 'bronze.player_valuations', 'importe informado imposible de convertir',
           count_if(try_cast(trim(market_value_in_eur) as number(18,2)) is null), count(*)
    from {{ source('bronze', 'player_valuations') }} where nullif(trim(market_value_in_eur), '') is not null
    union all
    select 'validez', 'bronze.games', 'fecha informada imposible de convertir',
           count_if(try_cast(trim(date) as date) is null), count(*)
    from {{ source('bronze', 'games') }} where nullif(trim(date), '') is not null
    union all
    select 'validez', 'silver.appearances', 'minutos o estadísticas negativas',
           count_if(least_ignore_nulls(minutes_played, goals, assists, yellow_cards, red_cards) < 0), count(*)
    from {{ ref('appearances') }}
    where coalesce(minutes_played, goals, assists, yellow_cards, red_cards) is not null
    union all
    select 'validez', 'silver.game_lineups', 'tipo fuera del dominio',
           count_if(type not in ('starting_lineup', 'substitutes')), count(*)
    from {{ ref('game_lineups') }} where type is not null
    union all
    select 'validez', 'silver.game_events', 'minuto menor que −1', count_if(minute < -1), count(*)
    from {{ ref('game_events') }} where minute is not null
    union all
    select 'validez', 'silver.game_events', 'minuto centinela −1', count_if(minute = -1), count(*)
    from {{ ref('game_events') }}
    union all
    select 'validez', 'silver.transfers', 'fee de transferencia negativo', count_if(transfer_fee < 0), count(*)
    from {{ ref('transfers') }} where transfer_fee is not null
    union all
    select 'validez', 'gold.fact_player_valuation', 'valoración igual a cero', count_if(market_value_in_eur = 0), count(*)
    from {{ ref('fact_player_valuation') }}
    union all
    select 'validez', 'gold.dim_player', 'altura fuera de 140 a 220 cm',
           count_if(height_in_cm not between 140 and 220), count(*)
    from {{ ref('dim_player') }} where height_in_cm is not null
)
select dimension, relation_name, check_name, coalesce(affected, 0) as affected, denominator
from checks
order by dimension, relation_name, check_name
