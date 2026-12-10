from pathlib import Path
from datetime import datetime
import sys
import re

import database

known_players = {
    "Baran": "ifucanucan",
    "Barış": "sbarcan",
    "Batu": None,
    "Burak": "Versilov",
    "Can": "bud",
    "Gökhan": "valence",
}

known_teams = {
    "BaBaBa\tBCG": ( [ "Baran", "Barış", "Batu" ], [ "Burak", "Can", "Gökhan" ] ),
    "BaBaBu\tBatuCG": ( [ "Baran", "Barış", "Burak" ], [ "Batu", "Can", "Gökhan" ] ),
    "BaBaBu\tBarışCG": ( [ "Baran", "Batu", "Burak" ], [ "Barış", "Can", "Gökhan" ] ),
}

match_types = {
    "BD": "kongor",
    "BP": "reborn",
}

def try_read_team( line ):
    if team := known_teams.get( line ):
        return team
    if re.fullmatch( r"\w+(\&\w+)*\t\w+(\&\w+)*", line ):
        team = tuple( side.split( "&" ) for side in line.split( "\t" ) )
        assert all( all( player in known_players for player in side ) for side in team )
        return team

def select_or_insert_team( connection, team ):
    legion_player_ids = database._select_player_ids( connection, team[ 0 ] )
    hellbourne_player_ids = database._select_player_ids( connection, team[ 1 ] )
    legion_team_id = database._select_or_insert_team( connection, legion_player_ids )
    hellbourne_team_id = database._select_or_insert_team( connection, hellbourne_player_ids )
    return ( legion_team_id, hellbourne_team_id )

def read_record( line ):
    assert re.fullmatch( r"\d+\.\d+\.\d+\t\d+\t\d+\t(BD|BP)", line )
    ( date, legion, hellbourne, match_type ) = line.split( "\t" )
    date = datetime.strptime( date, "%d.%m.%Y" )
    scores = ( int( legion ), int( hellbourne ) )
    platform = match_types[ match_type ]
    return ( date, scores, platform )

def insert_matches( connection, team_ids, date, scores, platform ):
    for score, winner in zip( scores, team_ids ):
        for _ in range( score ):
            insert_match( connection, team_ids, date, winner, platform )

def insert_match( connection, team_ids, date, winner, platform ):
    connection.execute( """
        INSERT INTO matches ( legion_team_id, hellbourne_team_id, played_at, winner_team_id, source, platform )
        VALUES ( :legion_team_id, :hellbourne_team_id, :played_at, :winner_team_id, 'doc', :platform )
    """, {
        "legion_team_id": team_ids[ 0 ],
        "hellbourne_team_id": team_ids[ 1 ],
        "played_at": date.replace( hour = 21 ).isoformat( ' ' ),
        "winner_team_id": winner,
        "platform": platform,
    } )

# helper for temporary chat command
def daily_scores( query ):
    known_teams = {
        "BaBaBa vs BCG": ( [ "Baran", "Barış", "Batu" ], [ "Burak", "Can", "Gökhan" ] ),
        "BaBaBu vs BatuCG": ( [ "Baran", "Barış", "Burak" ], [ "Batu", "Can", "Gökhan" ] ),
        "BaBaBu vs BarışCG": ( [ "Baran", "Batu", "Burak" ], [ "Barış", "Can", "Gökhan" ] ),
    }

    if not ( team := known_teams.get( query ) ):
        if not re.fullmatch( r"\w+(\&\w+)* vs \w+(\&\w+)*", query ):
            raise ValueError( "wrong team syntax" )
        team = tuple( side.split( "&" ) for side in query.split( " vs " ) )

    return database.select_daily_scores( team )

def main():
    path = Path( sys.argv[ 1 ] )
    assert path.is_file()
    db_path = path.with_suffix( ".db" )
    db_path.unlink( missing_ok = True )
    database.database_path = db_path
    database.initialize()

    # insert known players and their aliases
    for player, alias in known_players.items():
        database.insert_player( player )
        if alias: database.insert_alias( alias, player )

    # insert known teams
    with database._connect() as connection:
        for team_name, team in known_teams.items():
            team_ids = select_or_insert_team( connection, team )
            for side_name, side_id in zip( team_name.split(), team_ids ):
                connection.execute( """
                    UPDATE teams
                    SET name = :side_name
                    WHERE id = :side_id
                """, {
                    "side_name": side_name,
                    "side_id": side_id,
                } )

    # insert exported matches
    with path.open( encoding = "utf-8" ) as export:
        with database._connect() as connection:
            current_team_ids = None
            for line in export:
                try:
                    line = line.strip()
                    team = try_read_team( line )
                    if team:
                        current_team_ids = select_or_insert_team( connection, team )
                        continue
                    ( date, scores, platform ) = read_record( line )
                    insert_matches( connection, current_team_ids, date, scores, platform )
                except Exception as exception:
                    print( f"exception { exception } parsing line \"{ line }\"" )
                    raise

if __name__ == "__main__":
    main()
