from os import getenv
import enum
from enum import Enum
import threading
import random

import hero_sets
import players
import teams
import heroes
import sockets
import utils
import database

hero_set = getenv( "HERO_SET" ) or "reborn"
hero_set = getattr( hero_sets, hero_set )
pool_countdown_duration = int( getenv( "POOL_COUNTDOWN_DURATION" ) or 5 )
banning_countdown_duration = int( getenv( "BANNING_COUNTDOWN_DURATION" ) or 10 )
banning_duration = int( getenv( "BANNING_DURATION" ) or 30 )
picking_countdown_duration = int( getenv( "PICKING_COUNTDOWN_DURATION" ) or 10 )
picking_duration = int( getenv( "PICKING_DURATION" ) or 30 )
timer_extension = int( getenv( "TIMER_EXTENSION" ) or 10 )

team_size = 3
pool_size = 8

ban_count = int( getenv( "BAN_COUNT" ) or 4 )
veto_count = int( getenv( "VETO_COUNT" ) or 2 )
initial_pick_count = int( getenv( "INITIAL_PICK_COUNT" ) or 1 )
later_pick_count = int( getenv( "LATER_PICK_COUNT" ) or 2 )

def serialize_settings():
    return {
        "banning_duration": banning_duration,
        "picking_duration": picking_duration,
        "pool_size": pool_size,
        "ban_count": ban_count,
        "veto_count": veto_count,
        "initial_pick_count": initial_pick_count,
        "later_pick_count": later_pick_count,
    }

def set_setting( player, setting, value ):
    if phase != Phase.lobby:
        return

    try:
        value = int( value or 0 )
    except ValueError:
        sockets.message( "settings_error", error = "Invalid value." ).emit( to = player.session_id )
        return

    minimum_phase_duration = 5
    match setting:
        case "banning_duration":
            global banning_duration
            if value == banning_duration: return
            if value < minimum_phase_duration:
                sockets.message( "settings_error", error = "Duration too low." ).emit( to = player.session_id )
                return
            banning_duration = value

        case "picking_duration":
            global picking_duration
            if value == picking_duration: return
            if value < minimum_phase_duration:
                sockets.message( "settings_error", error = "Duration too low." ).emit( to = player.session_id )
                return
            picking_duration = value

        case "pool_size":
            global pool_size
            if value == pool_size: return
            sockets.message( "settings_error", error = "Pool size setting not yet implemented." ).emit( to = player.session_id )
            return

        case "ban_count":
            global ban_count
            if value == ban_count: return
            if value < 0:
                sockets.message( "settings_error", error = "Ban count cannot be negative." ).emit( to = player.session_id )
                return
            if value == 0:
                sockets.message( "settings_error", error = "Zero bans not yet implemented." ).emit( to = player.session_id )
                return
            ban_count = value

        case "veto_count":
            global veto_count
            if value == veto_count: return
            if value < 0:
                sockets.message( "settings_error", error = "Veto count cannot be negative." ).emit( to = player.session_id )
                return
            veto_count = value

        case "initial_pick_count":
            global initial_pick_count
            if value == initial_pick_count: return
            if value < 1:
                sockets.message( "settings_error", error = "Pick count must be at least 1." ).emit( to = player.session_id )
                return
            initial_pick_count = value

        case "later_pick_count":
            global later_pick_count
            if value == later_pick_count: return
            if value < 1:
                sockets.message( "settings_error", error = "Pick count must be at least 1." ).emit( to = player.session_id )
                return
            later_pick_count = value

        case _:
            assert False

    sockets.emit_update_settings()
    sockets.message( "settings_change", player = player.id, setting = setting, value = value ).emit()

## STATE ##
phase = None
timer = None
is_reverse_draft = None
first_ban = None
active_team = None
remaining_picks = 0
match_id = None
winner = None

class Phase( Enum ):
    lobby = enum.auto()
    pool_countdown = enum.auto()
    banning_countdown = enum.auto()
    banning = enum.auto()
    picking_countdown = enum.auto()
    picking = enum.auto()
    match_in_progress = enum.auto()
    results = enum.auto()

def initialize_state():
    global phase
    phase = Phase.lobby
    global is_reverse_draft
    is_reverse_draft = False
    global first_ban
    first_ban = teams.legion

def serialize_state():
    return {
        "phase": phase.name,
        "reverse_draft": is_reverse_draft,
        "first_ban": first_ban.name,
        "stats": { stat.name: stat.is_enabled for stat in heroes.stats },
        "active_team": active_team.name if active_team else None,
        "remaining_picks": remaining_picks,
        "winner": winner.name if winner else None,
        "timer": timer.serialize() if timer else None,
    }

def set_phase( new_phase, seconds, callback ):
    global phase
    phase = new_phase
    set_timer( seconds, callback )
    sockets.emit_update_state()

def set_timer( seconds, callback ):
    global timer
    if timer: timer.cancel()

    if seconds == 0:
        if callback: callback()
    else:
        timer = utils.Timer( callback )
        timer.start( seconds )

def can_modify_timer():
    if not timer: return False
    return phase in ( Phase.banning, Phase.picking )

def pause_timer( player ):
    if not can_modify_timer(): return
    if timer.try_pause():
        sockets.emit_update_state()
        sockets.message( "pause_timer", player = player.id ).emit()

def resume_timer( player ):
    if not can_modify_timer(): return
    if timer.try_resume():
        sockets.emit_update_state()
        sockets.message( "resume_timer", player = player.id ).emit()

def extend_timer( player ):
    if not can_modify_timer(): return
    if timer.try_extend( timer_extension ):
        sockets.emit_update_state()
        sockets.message( "extend_timer", player = player.id, seconds = timer_extension ).emit()

def toggle_reverse_draft( player ):
    if phase != Phase.lobby:
        return

    global is_reverse_draft
    is_reverse_draft = not is_reverse_draft
    sockets.emit_update_state()
    sockets.message( "enable_reverse_draft" if is_reverse_draft else "disable_reverse_draft", player = player.id ).emit()

def set_first_ban( player, team ):
    if phase != Phase.lobby:
        return

    global first_ban
    if first_ban == team:
        return

    first_ban = team
    sockets.emit_update_state()
    sockets.message( "set_first_ban", player = player.id, team = team.name ).emit()

def toggle_stat( player, stat ):
    if phase != Phase.lobby:
        return

    stat.is_enabled = not stat.is_enabled
    sockets.emit_update_state()
    sockets.message( "enable_stat" if stat.is_enabled else "disable_stat", player = player.id, stat = stat.name ).emit()

def click_slot( player, team, index ):
    assert team is not teams.observers
    if phase == Phase.lobby:
        move_to_slot( player, team, index )
    else:
        swap_with_slot( player, team, index )

def move_to_slot( player, team, index ):
    slot_player = team.get( index )
    if slot_player == player:
        player.set_team( teams.observers )
        return

    if slot_player:
        return

    if player.team == team:
        team.set_player_index( player, index )
    else:
        player.set_team( team, index )

def swap_with_slot( player, team, index ):
    if team != player.team:
        return

    other_player = team.get( index )
    if not other_player:
        return

    if player == other_player:
        return

    if player.swap_request == other_player:
        player.set_swap_request( None )
        return

    if other_player.swap_request == player:
        player.accept_swap_request( other_player )
        return

    if not player.hero and not other_player.hero:
        return

    player.set_swap_request( other_player )

def can_start_draft( blockers = None ):
    if phase != Phase.lobby:
        return False

    conditions = utils.Conditions( blockers )
    conditions.add( lambda: sum( 1 for stat in heroes.stats if stat.is_enabled ) > 0, "cannot_start_no_stats" )
    database.validate_teams( teams.collect_names(), conditions )
    return bool( conditions )

def serialize_can_start_draft():
    blockers = []
    return {
        "blocked": not can_start_draft( blockers ),
        "blockers": blockers,
    }

def serialize_tallies():
    ( legion_player_names, hellbourne_player_names ) = teams.collect_names()
    current = database.select_tally( ( legion_player_names, hellbourne_player_names ) )
    seated = database.select_seated_tallies( legion_player_names + hellbourne_player_names )
    if current:
        current_team_ids = { current[ "legion_team_id" ], current[ "hellbourne_team_id" ] }
        for tally in seated:
            if { tally[ "legion_team" ][ "id" ], tally[ "hellbourne_team" ][ "id" ] } == current_team_ids:
                tally[ "is_current" ] = True
        del current[ "legion_team_id" ]
        del current[ "hellbourne_team_id" ]
    for tally in seated:
        del tally[ "legion_team" ][ "id" ]
        del tally[ "hellbourne_team" ][ "id" ]
    return {
        "current": current,
        "seated": sorted( seated, key = lambda tally: tally[ "last_played_at" ], reverse = True ),
    }

def serialize_all_tallies():
    tallies = database.select_all_tallies()
    for tally in tallies:
        del tally[ "legion_team" ][ "id" ]
        del tally[ "hellbourne_team" ][ "id" ]
    return sorted( tallies, key = lambda tally: (
        len( tally[ "legion_team" ][ "player_names" ] ) + len( tally[ "hellbourne_team" ][ "player_names" ] ),
        tally[ "last_played_at" ],
    ), reverse = True )

def start_draft( player ):
    if not can_start_draft():
        return

    sockets.message( "start_draft", player = player.id ).emit()

    set_phase( Phase.pool_countdown, pool_countdown_duration, pool_countdown_callback )
    draft_countdown( pool_countdown_duration )

def draft_countdown( seconds ):
    if phase != Phase.pool_countdown: return
    if seconds == 0: return
    sockets.message( "draft_countdown", seconds = seconds ).emit()
    threading.Timer( 1, draft_countdown, [ seconds - 1 ] ).start()

def cancel_draft( player ):
    if phase in ( Phase.lobby, Phase.results ):
        return
    reset_draft()
    sockets.message( "cancel_draft", player = player.id ).emit()

def end_draft( player ):
    if phase != Phase.results:
        return
    reset_draft()
    sockets.message( "end_draft", player = player.id ).emit()

def reset_draft( clear_players = False ):
    global active_team
    active_team = None
    global remaining_picks
    remaining_picks = 0
    global match_id
    match_id = None
    global winner
    winner = None
    heroes.reset()
    if clear_players:
        players.clear()
        teams.clear()
    else:
        players.reset()
    set_phase( Phase.lobby, 0, None )

def pool_countdown_callback():
    heroes.generate_pool()
    set_phase( Phase.banning_countdown, banning_countdown_duration, banning_countdown_callback )

def dibs_hero( player, hero ):
    if phase not in ( Phase.banning_countdown, Phase.banning, Phase.picking_countdown, Phase.picking ):
        return

    if player.is_observer():
        return

    if player.hero:
        return

    if hero.is_banned:
        return
    if hero.is_picked:
        return

    player.toggle_dibs( hero )

def banning_countdown_callback():
    global active_team
    active_team = first_ban
    set_phase( Phase.banning, banning_duration, banning_timer_callback )

def veto_hero( player, hero ):
    if phase not in ( Phase.banning_countdown, Phase.banning ):
        return

    if player.is_observer():
        return

    if hero.is_banned:
        return
    if hero.is_picked:
        return

    player.toggle_veto( hero )

def ban_hero( player, hero, is_veto = False ):
    if phase != Phase.banning:
        return

    global active_team
    if player and player.team != active_team:
        return

    if hero.is_banned:
        return

    hero.set_banned()
    players.check_dibs_veto( hero )

    sockets.emit_update_hero( hero )
    if player:
        sockets.message( "player_ban_hero", player = player.id, hero = hero.name ).emit()
    elif is_veto:
        sockets.message( "vote_ban_hero", hero = hero.name ).emit()
    else:
        sockets.message( "fate_ban_hero", hero = hero.name ).emit()

    timer.cancel()

    if heroes.calc_ban_count() == ban_count:
        players.clear_veto()
        active_team = None
        set_phase( Phase.picking_countdown, picking_countdown_duration, picking_countdown_callback )
    else:
        active_team = active_team.get_other()
        set_phase( Phase.banning, banning_duration, banning_timer_callback )

def banning_timer_callback():
    hero, is_veto = active_team.get_random_ban()
    ban_hero( None, hero, is_veto )

def start_picking( team, pick_count ):
    picking_players = team.picking_players() if not is_reverse_draft else team.get_other().picking_players()
    if not picking_players:
        complete_draft()
        return

    global active_team
    active_team = team
    global remaining_picks
    remaining_picks = min( pick_count, len( picking_players ) )
    set_phase( Phase.picking, picking_duration, picking_timer_callback )

def complete_draft():
    global active_team
    active_team = None
    set_phase( Phase.match_in_progress, 0, None )

    global match_id
    match_id = database.insert_match( teams.collect_names() )
    utils.log( f"recorded match { match_id }" )
    sockets.emit_update_tallies()
    sockets.emit_update_all_tallies()

def set_winner( player, team ):
    global winner
    if phase not in ( Phase.match_in_progress, Phase.results ):
        return
    if team == winner:
        return
    if phase == Phase.match_in_progress and not team:
        return

    database.update_match_winner( match_id, team )
    winner = team
    sockets.emit_update_tallies()
    sockets.emit_update_all_tallies()
    if phase == Phase.match_in_progress:
        set_phase( Phase.results, 0, None )
    else:
        sockets.emit_update_state()

    if team:
        sockets.message( "set_winner", player = player.id, team = team.name ).emit()
    else:
        sockets.message( "clear_winner", player = player.id ).emit()

def picking_countdown_callback():
    start_picking( first_ban, initial_pick_count )

def pick_hero( player, hero, is_fate = False ):
    if phase != Phase.picking:
        return

    if player and player.team != active_team:
        return
    if not is_reverse_draft and player.hero:
        return

    if not hero.is_available():
        return

    denied_players = [ p for p in active_team.get_other().players if p and p.dibs == hero ] if not is_fate else []

    picking_player = player if not is_reverse_draft else active_team.get_other().picking_players()[ 0 ]
    picking_player.set_hero( hero )
    hero.set_picked()
    players.check_dibs_veto( hero )

    sockets.emit_update_hero( hero )
    sockets.emit_hero_picked( hero, bool( denied_players ) )
    sockets.message( "player_pick_hero" if not is_fate else "fate_pick_hero", player = player.id if player else None, hero = hero.name ).emit()
    for denied_player in denied_players:
        sockets.message( "counter_pick", player = player.id, hero = hero.name, other_player = denied_player.id ).emit()

    global remaining_picks
    remaining_picks -= 1
    if remaining_picks > 0:
        return

    timer.cancel()

    start_picking( active_team.get_other(), later_pick_count )

def picking_timer_callback():
    if not is_reverse_draft:
        for _ in range( remaining_picks ):
            picking_players = active_team.picking_players()
            assert picking_players
            player = random.choice( [ player for player in picking_players if player.dibs ] or picking_players )
            hero = player.dibs if player.dibs else active_team.get_random_pick()
            pick_hero( player, hero, is_fate = not player.dibs )
    else:
        for _ in range( remaining_picks ):
            dibs_players = [ player for player in active_team.players if player and player.dibs ]
            player = random.choice( dibs_players ) if dibs_players else None
            hero = player.dibs if player else active_team.get_other().get_random_pick()
            pick_hero( player, hero, is_fate = not player )
