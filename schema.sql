-- version 0
CREATE TABLE players (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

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
