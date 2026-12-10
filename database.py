import sqlite3
from os import getenv
from contextlib import contextmanager, closing
from pathlib import Path
from datetime import datetime, timedelta
import re
import itertools

import utils

database_path = getenv( "DATABASE_PATH" ) or "hon_draft.db"
schema_path = "schema.sql"

@contextmanager
def _connect( *, read_only = False ):
    connection = sqlite3.connect( database_path, autocommit = True )
    connection.row_factory = sqlite3.Row
    try:
        if read_only:
            connection.execute( "PRAGMA query_only = ON" )
        connection.execute( "PRAGMA foreign_keys = ON" )
        connection.execute( "BEGIN" )
        yield connection
        connection.execute( "COMMIT" )
    finally:
        connection.close()

def get_version():
    with _connect() as connection:
        return connection.execute( "PRAGMA user_version" ).fetchone()[ 0 ]

def initialize():
    current_version = get_version()
    utils.log( f"database version { current_version }" )

    schema = Path( schema_path ).read_text( encoding = "utf-8" )
    match = re.search( fr"^-- version { current_version }$", schema, flags = re.MULTILINE )
    if not match: return

    utils.log( "applying database migration" )
    migration = schema[ match.start(): ]
    with _connect() as connection:
        connection.executescript( migration )
    utils.log( f"new database version { get_version() }" )

query_row_limit = 20
def run_query( query, *, read_only = False ):
    if not read_only:
        backup()
    with _connect( read_only = read_only ) as connection:
        cursor = connection.execute( query )
        return {
            "columns": [ column[ 0 ] for column in cursor.description ] if cursor.description else None,
            "rows": [ list( row ) for row in cursor.fetchmany( query_row_limit ) ],
            "remaining_row_count": sum( 1 for _ in cursor ),
            "affected_row_count": cursor.rowcount,
        }

backup_count = 5
backup_folder_name = "database_backups"
def backup():
    backup_folder = Path( database_path ).parent / backup_folder_name
    backup_folder.mkdir( exist_ok = True )
    backup_file_stem = Path( database_path ).stem
    backups = [ file for file in backup_folder.iterdir() if file.is_file()
        and file.stem.startswith( backup_file_stem ) and file.suffix == ".db" ]
    backups = sorted( backups, reverse = True )
    for old_backup in backups[ backup_count - 1: ]:
        old_backup.unlink()
    backup_path = backup_folder / ( backup_file_stem + datetime.now().strftime( "_%y%m%d-%H%M%S.db" ) )
    with closing( sqlite3.connect( database_path ) ) as connection, \
         closing( sqlite3.connect( backup_path ) ) as backup_connection:
        connection.backup( backup_connection )
    return backup_path

def replace( file ):
    upload_path = Path( database_path ).parent / ( Path( database_path ).stem + "_last_upload.db" )
    file.save( upload_path )
    with closing( sqlite3.connect( upload_path ) ) as upload_connection:
        integrity = upload_connection.execute( "PRAGMA integrity_check" ).fetchone()[ 0 ]
    if integrity != "ok":
        raise sqlite3.DatabaseError( f"uploaded database failed the integrity check: { integrity }" )
    backup()
    with closing( sqlite3.connect( upload_path ) ) as upload_connection, \
         closing( sqlite3.connect( database_path ) ) as connection:
        upload_connection.backup( connection )

def _make_name_key( name ):
    return name.strip().casefold()

def _select_player_id( connection, name ):
    row = connection.execute( """
        SELECT id FROM players WHERE name_key = :key
        UNION
        SELECT player_id FROM aliases WHERE alias_key = :key
    """, {
        "key": _make_name_key( name ),
    } ).fetchone()
    return row[ 0 ] if row else None

def _select_player_ids( connection, names ):
    return [ _select_player_id( connection, name ) for name in names ]

def insert_player( name ):
    with _connect() as connection:
        return connection.execute( """
            INSERT INTO players ( name, name_key ) VALUES ( :name, :name_key )
        """, {
            "name": name.strip(),
            "name_key": _make_name_key( name ),
        } ).lastrowid

def insert_alias( alias, player_name ):
    with _connect() as connection:
        connection.execute( """
            INSERT INTO aliases ( alias_key, player_id ) VALUES ( :alias_key, (
                SELECT id FROM players WHERE name_key = :name_key
            ) )
        """, {
            "alias_key": _make_name_key( alias ),
            "name_key": _make_name_key( player_name ),
        } )

def _make_member_key( player_ids ):
    return ",".join( str( player_id ) for player_id in sorted( player_ids ) )

def _select_team_id( connection, member_key ):
    row = connection.execute( """
        SELECT id FROM teams WHERE member_key = :member_key
    """, {
        "member_key": member_key,
    } ).fetchone()
    return row[ 0 ] if row else None

def _select_or_insert_team( connection, player_ids ):
    member_key = _make_member_key( player_ids )
    team_id = _select_team_id( connection, member_key )
    if team_id is not None:
        return team_id

    team_id = connection.execute( """
        INSERT INTO teams ( member_key ) VALUES ( :member_key )
    """, {
        "member_key": member_key,
    } ).lastrowid
    connection.executemany( """
        INSERT INTO team_players ( team_id, player_id ) VALUES ( :team_id, :player_id )
    """, [ {
        "team_id": team_id,
        "player_id": player_id,
    } for player_id in player_ids ] )
    return team_id

def _validate_teams( connection, teams, conditions ):
    conditions.add( lambda: all( teams ), "cannot_start_empty_teams" )
    legion_player_ids = _select_player_ids( connection, teams[ 0 ] )
    hellbourne_player_ids = _select_player_ids( connection, teams[ 1 ] )
    player_ids = legion_player_ids + hellbourne_player_ids
    conditions.add( lambda: None not in player_ids, "cannot_start_unknown_players" )
    known_ids = [ player_id for player_id in player_ids if player_id is not None ]
    conditions.add( lambda: len( known_ids ) == len( set( known_ids ) ), "cannot_start_duplicate_players" )
    return ( legion_player_ids, hellbourne_player_ids )

def validate_teams( teams, conditions ):
    if conditions.should_stop(): return
    with _connect() as connection:
        _validate_teams( connection, teams, conditions )

def insert_match( teams ):
    with _connect() as connection:
        conditions = utils.Conditions()
        legion_player_ids, hellbourne_player_ids = _validate_teams( connection, teams, conditions )
        assert conditions

        legion_team_id = _select_or_insert_team( connection, legion_player_ids )
        hellbourne_team_id = _select_or_insert_team( connection, hellbourne_player_ids )
        return connection.execute( """
            INSERT INTO matches ( legion_team_id, hellbourne_team_id ) VALUES ( :legion_team_id, :hellbourne_team_id )
        """, {
            "legion_team_id": legion_team_id,
            "hellbourne_team_id": hellbourne_team_id,
        } ).lastrowid

def update_match_winner( match_id, team ):
    with _connect() as connection:
        rowcount = connection.execute( """
            UPDATE matches
            SET winner_team_id = CASE :team WHEN 'legion' THEN legion_team_id WHEN 'hellbourne' THEN hellbourne_team_id END
            WHERE id = :match_id
        """, {
            "team": team.name if team else None,
            "match_id": match_id,
        } ).rowcount
        assert rowcount == 1

_tallies_cte = """
    tallies AS (
        SELECT
            min( legion_team_id, hellbourne_team_id ) AS low_team_id,
            max( legion_team_id, hellbourne_team_id ) AS high_team_id,
            count( winner_team_id ) AS completed_count,
            sum( winner_team_id IS min( legion_team_id, hellbourne_team_id ) ) AS low_win_count,
            sum( winner_team_id IS max( legion_team_id, hellbourne_team_id ) ) AS high_win_count
        FROM matches
        WHERE platform = 'reborn'
        GROUP BY low_team_id, high_team_id
    )
"""

def select_tally( teams ):
    with _connect() as connection:
        legion_player_ids = _select_player_ids( connection, teams[ 0 ] )
        hellbourne_player_ids = _select_player_ids( connection, teams[ 1 ] )
        if None in legion_player_ids + hellbourne_player_ids:
            return None

        cte = f"WITH { _tallies_cte }"
        row = connection.execute( cte + """
            SELECT
                :legion_team_id AS legion_team_id,
                :hellbourne_team_id AS hellbourne_team_id,
                CASE WHEN low_team_id = :legion_team_id THEN low_win_count ELSE high_win_count END AS legion_win_count,
                CASE WHEN low_team_id = :legion_team_id THEN high_win_count ELSE low_win_count END AS hellbourne_win_count,
                completed_count
            FROM tallies
            WHERE low_team_id = min( :legion_team_id, :hellbourne_team_id )
            AND high_team_id = max( :legion_team_id, :hellbourne_team_id )
        """, {
            "legion_team_id": _select_team_id( connection, _make_member_key( legion_player_ids ) ),
            "hellbourne_team_id": _select_team_id( connection, _make_member_key( hellbourne_player_ids ) ),
        } ).fetchone()
        return dict( row ) if row else None

def _select_team_info( connection, team_id ):
    rows = connection.execute( """
        SELECT teams.name AS team_name, players.name AS player_name
        FROM teams
        JOIN team_players ON team_players.team_id = teams.id
        JOIN players ON players.id = team_players.player_id
        WHERE teams.id = :team_id
        ORDER BY players.name_key
    """, {
        "team_id": team_id,
    } ).fetchall()
    if not rows: return None
    return {
        "id": team_id,
        "name": rows[ 0 ][ "team_name" ],
        "player_names": [ row[ "player_name" ] for row in rows ],
    }

def _convert_raw_tally( connection, raw_tally ):
    ( legion_team_id, hellbourne_team_id, last_played_at ) = connection.execute( """
        SELECT legion_team_id, hellbourne_team_id, played_at FROM matches
        WHERE min( legion_team_id, hellbourne_team_id ) = :low_team_id
        AND max( legion_team_id, hellbourne_team_id ) = :high_team_id
        AND platform = 'reborn'
        ORDER BY played_at DESC, id DESC
        LIMIT 1
    """, {
        "low_team_id": raw_tally[ "low_team_id" ],
        "high_team_id": raw_tally[ "high_team_id" ],
    } ).fetchone()
    return {
        "legion_team": _select_team_info( connection, legion_team_id ),
        "hellbourne_team": _select_team_info( connection, hellbourne_team_id ),
        "legion_win_count": raw_tally[ "low_win_count" ] if raw_tally[ "low_team_id" ] == legion_team_id else raw_tally[ "high_win_count" ],
        "hellbourne_win_count": raw_tally[ "low_win_count" ] if raw_tally[ "low_team_id" ] == hellbourne_team_id else raw_tally[ "high_win_count" ],
        "completed_count": raw_tally[ "completed_count" ],
        "last_played_at": last_played_at,
    }

def select_seated_tallies( player_names ):
    with _connect() as connection:
        player_ids = _select_player_ids( connection, player_names )
        if None in player_ids or len( player_ids ) != len( set( player_ids ) ):
            return []

        connection.execute( """
            CREATE TEMP TABLE seated_players ( player_id INTEGER PRIMARY KEY )
        """ )
        connection.executemany( """
            INSERT INTO seated_players ( player_id ) VALUES ( :player_id )
        """, [ {
            "player_id": player_id,
        } for player_id in player_ids ] )

        seated_teams_cte = """
            seated_teams AS (
                SELECT team_id, count( * ) AS player_count
                FROM team_players
                GROUP BY team_id
                HAVING count( * ) = sum( player_id IN ( SELECT player_id FROM seated_players ) )
            )
        """
        cte = f"WITH { _tallies_cte }, { seated_teams_cte }"
        raw_tallies = connection.execute( cte + """
            SELECT tallies.*
            FROM tallies
            JOIN seated_teams AS low_team ON low_team.team_id = tallies.low_team_id
            JOIN seated_teams AS high_team ON high_team.team_id = tallies.high_team_id
            WHERE low_team.player_count + high_team.player_count = :player_count
        """, {
            "player_count": len( player_ids ),
        } ).fetchall()
        return [ _convert_raw_tally( connection, raw_tally ) for raw_tally in raw_tallies ]

def select_all_tallies():
    with _connect() as connection:
        cte = f"WITH { _tallies_cte }"
        raw_tallies = connection.execute( cte + """
            SELECT * FROM tallies
        """ ).fetchall()
        return [ _convert_raw_tally( connection, raw_tally ) for raw_tally in raw_tallies ]

def _calc_match_date( match ):
    # matches until 06:00 count for the previous night
    return ( datetime.fromisoformat( match[ "played_at" ] ) - timedelta( hours = 6 ) ).date()

def select_daily_scores( teams ):
    with _connect() as connection:
        legion_player_ids = _select_player_ids( connection, teams[ 0 ] )
        hellbourne_player_ids = _select_player_ids( connection, teams[ 1 ] )
        if not all( legion_player_ids + hellbourne_player_ids ):
            raise ValueError( "unknown team or player" )
        legion_team_id = _select_team_id( connection, _make_member_key( legion_player_ids ) )
        hellbourne_team_id = _select_team_id( connection, _make_member_key( hellbourne_player_ids ) )
        matches = connection.execute( """
            SELECT played_at, winner_team_id
            FROM MATCHES
            WHERE min( legion_team_id, hellbourne_team_id ) = min( :legion_team_id, :hellbourne_team_id )
            AND max( legion_team_id, hellbourne_team_id ) = max( :legion_team_id, :hellbourne_team_id )
            AND platform = 'reborn'
            ORDER BY played_at
        """, {
            "legion_team_id": legion_team_id,
            "hellbourne_team_id": hellbourne_team_id,
        } ).fetchall()
        scores = []
        for date, matches in itertools.groupby( matches, _calc_match_date ):
            winner_ids = [ match[ "winner_team_id" ] for match in matches ]
            legion_win_count = winner_ids.count( legion_team_id )
            hellbourne_win_count = winner_ids.count( hellbourne_team_id )
            scores.append( [ date.isoformat(), legion_win_count, hellbourne_win_count ] )
        return {
            "columns": [ "date", "legion_win_count", "hellbourne_win_count" ],
            "rows": scores,
            "remaining_row_count": 0,
            "affected_row_count": -1,
        }
