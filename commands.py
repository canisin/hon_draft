from flask import request
from flask_socketio import emit
import traceback

import sockets
import draft
import utils
import dice
import database
import export_honzor_scores

commands = []

def command( command, help ):
    def decorator( function ):
        commands.append( ( command, help, function ) )
        return function
    return decorator

@command( "help", "prints help" )
def print_help( player, parameters ):
    for command, help, function in commands:
        sockets.message( "command_help", command = command, help = help ).emit( to = request.sid )

@command( "name", "sets player name" )
def set_name( player, name ):
    if not name: return
    # tell the client to make a request to set the cookie
    emit( "set-name", name )

@command( "player", "adds a player with the given name" )
def add_player( player, name ):
    database.insert_player( name )
    sockets.message( "add_player", player = player.id, name = name ).emit()
    sockets.emit_update_can_start_draft()
    sockets.emit_update_tallies()

@command( "alias", "adds an alias<br><b>/alias player</b> adds your current name as an alias for <i>player</i><br><b>/alias player, alias</b> adds <i>alias</i> as an alias for <i>player</i>" )
def add_alias( player, parameters ):
    ( name, separator, alias ) = parameters.partition( "," )
    alias = alias if separator else player.name
    database.insert_alias( alias, name )
    sockets.message( "add_alias", player = player.id, alias = alias, name = name ).emit()
    sockets.emit_update_can_start_draft()
    sockets.emit_update_tallies()

@command( "db_query", "runs a read-only query on the database" )
def database_query( player, query, *, read_only = True ):
    result = database.run_query( query, read_only = read_only )
    sockets.message( "db_query", player = player.id, query = query, **result, read_only = read_only ).emit()

@command( "db_exec", "executes a database query that is allowed to modify data" )
def database_exec( player, query ):
    database_query( player, query, read_only = False )

@command( "daily_scores", "queries the database for the daily score breakdown of the given teams, the teams must be specified as <code>team vs team</code>, with the teams matching one of the teams in the <b>All Scores</b> list. The 3v3 team names are case sensitive." )
def daily_scores( player, query ):
    result = export_honzor_scores.daily_scores( query )
    sockets.message( "db_query", player = player.id, query = "daily_scores", **result, read_only = True ).emit()

@command( "db_download", "downloads a copy of the database file" )
def database_download( player, parameters ):
    # tell the client to navigate to the correct route
    emit( "navigate", "database" )

@command( "db_upload", "replaces the database with an uploaded file" )
def database_upload( player, parameters ):
    # tell the client to upload the file to the correct route
    emit( "upload", ( "database", ".db" ) )

@command( "reset", "resets the server" )
def reset_server( player, parameters ):
    utils.log( "resetting server" )
    draft.reset_draft( clear_players = True )
    sockets.message( "server_reset", player = player.id ).emit()

@command( "roll", "rolls dice" )
def roll_dice( player, expression ):
    if expression == "help":
        sockets.message( "dice_help" ).emit( to = request.sid )
        return

    expression = dice.DiceExpression.parse( expression )
    if not expression:
        sockets.message( "dice_error" ).emit( to = request.sid )
        sockets.message( "dice_help" ).emit( to = request.sid )
        return

    sockets.message( "dice_roll", player = player.id, expression = expression.to_string(), roll = expression.roll() ).emit()

def try_dispatch( player, message ):
    if message[:1] != "/": return False
    ( command, _, parameters ) = message[1:].partition( " " )
    dispatch( player, command, parameters )
    return True

def dispatch( player, command, parameters ):
    function = next( ( function for _command, help, function in commands if _command == command ), None )
    if not function:
        sockets.message( "unrecognized_command" ).emit( to = request.sid )
        return
    try:
        function( player, parameters )
    except Exception as exception:
        utils.log( f"Error handling command '{ command }':\n{ traceback.format_exc() }" )
        sockets.message( "command_exception", exception = str( exception ) ).emit( to = request.sid )
