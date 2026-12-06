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

CREATE TRIGGER aliases_insert_name_key_clash BEFORE INSERT ON aliases
WHEN EXISTS ( SELECT 1 FROM players WHERE name_key = NEW.alias_key )
BEGIN
    SELECT RAISE( ABORT, 'alias key clashes with a player name key' );
END;

CREATE TRIGGER aliases_update_name_key_clash BEFORE UPDATE OF alias_key ON aliases
WHEN EXISTS ( SELECT 1 FROM players WHERE name_key = NEW.alias_key )
BEGIN
    SELECT RAISE( ABORT, 'alias key clashes with a player name key' );
END;

CREATE TRIGGER players_insert_alias_key_clash BEFORE INSERT ON players
WHEN EXISTS ( SELECT 1 FROM aliases WHERE alias_key = NEW.name_key )
BEGIN
    SELECT RAISE( ABORT, 'player name key clashes with an alias key' );
END;

CREATE TRIGGER players_update_alias_key_clash BEFORE UPDATE OF name_key ON players
WHEN EXISTS ( SELECT 1 FROM aliases WHERE alias_key = NEW.name_key )
BEGIN
    SELECT RAISE( ABORT, 'player name key clashes with an alias key' );
END;

CREATE TABLE teams (
    id INTEGER PRIMARY KEY,
    member_key TEXT NOT NULL UNIQUE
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

PRAGMA user_version = 1;
