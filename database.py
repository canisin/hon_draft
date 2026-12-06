import sqlite3
from os import getenv
from contextlib import contextmanager
from pathlib import Path
import re

import utils

database_path = getenv( "DATABASE_PATH" ) or "hon_draft.db"
schema_path = "schema.sql"

@contextmanager
def _connect():
    connection = sqlite3.connect( database_path, autocommit = True )
    try:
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
