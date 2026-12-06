-- version 0
CREATE TABLE players (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE CHECK ( name_key != '' ),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE aliases (
    alias_key TEXT PRIMARY KEY CHECK ( alias_key != '' ),
    player_id INTEGER NOT NULL REFERENCES players( id )
);

CREATE TRIGGER players_insert_trigger BEFORE INSERT ON players
BEGIN
    SELECT RAISE( ABORT, 'player name is empty' )
    WHERE NEW.name_key = '';
    SELECT RAISE( ABORT, 'player name already exists' )
    WHERE EXISTS ( SELECT 1 FROM players WHERE name_key = NEW.name_key );
    SELECT RAISE( ABORT, 'player name already exists as an alias' )
    WHERE EXISTS ( SELECT 1 FROM aliases WHERE alias_key = NEW.name_key );
END;

CREATE TRIGGER players_update_name_key_trigger BEFORE UPDATE OF name_key ON players
BEGIN
    SELECT RAISE( ABORT, 'player name already exists as an alias' )
    WHERE EXISTS ( SELECT 1 FROM aliases WHERE alias_key = NEW.name_key );
END;

CREATE TRIGGER aliases_insert_trigger BEFORE INSERT ON aliases
BEGIN
    SELECT RAISE( ABORT, 'player name not found' )
    WHERE NEW.player_id IS NULL;
    SELECT RAISE( ABORT, 'alias is empty' )
    WHERE NEW.alias_key = '';
    SELECT RAISE( ABORT, 'alias already exists' )
    WHERE EXISTS ( SELECT 1 FROM aliases WHERE alias_key = NEW.alias_key );
    SELECT RAISE( ABORT, 'alias already exists as a player name' )
    WHERE EXISTS ( SELECT 1 FROM players WHERE name_key = NEW.alias_key );
END;

CREATE TRIGGER aliases_update_alias_key_trigger BEFORE UPDATE OF alias_key ON aliases
BEGIN
    SELECT RAISE( ABORT, 'alias already exists as a player name' )
    WHERE EXISTS ( SELECT 1 FROM players WHERE name_key = NEW.alias_key );
END;

CREATE TABLE teams (
    id INTEGER PRIMARY KEY,
    member_key TEXT NOT NULL UNIQUE,
    name TEXT
);

CREATE TABLE team_players (
    team_id INTEGER NOT NULL REFERENCES teams( id ),
    player_id INTEGER NOT NULL REFERENCES players( id ),
    PRIMARY KEY ( team_id, player_id )
);

CREATE TABLE matches (
    id INTEGER PRIMARY KEY,
    played_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    legion_team_id INTEGER NOT NULL REFERENCES teams( id ),
    hellbourne_team_id INTEGER NOT NULL REFERENCES teams( id ),
    winner_team_id INTEGER REFERENCES teams( id ),
    CHECK ( legion_team_id != hellbourne_team_id ),
    CHECK ( winner_team_id IN ( legion_team_id, hellbourne_team_id ) )
);

CREATE VIEW tallies AS
SELECT
    min( legion_team_id, hellbourne_team_id ) AS low_team_id,
    max( legion_team_id, hellbourne_team_id ) AS high_team_id,
    count( winner_team_id ) AS completed_count,
    sum( winner_team_id IS min( legion_team_id, hellbourne_team_id ) ) AS low_win_count,
    sum( winner_team_id IS max( legion_team_id, hellbourne_team_id ) ) AS high_win_count
FROM matches
GROUP BY low_team_id, high_team_id;

PRAGMA user_version = 1;
