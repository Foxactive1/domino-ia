"""Servidor de salas multiplayer; uma instância/worker mantém o estado em memória."""
import os
import secrets
import threading
import time
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory
from flask_socketio import SocketIO
from online_game import InvalidMove, move, new_round, state_for

BASE = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=None)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', secrets.token_hex(32))
socketio = SocketIO(app, async_mode='threading', cors_allowed_origins=None, max_http_buffer_size=8192)
rooms = {}
lock = threading.RLock()
TTL = int(os.environ.get('ROOM_TTL_SECONDS', '7200'))
MAX_ROOMS = int(os.environ.get('MAX_ROOMS', '300'))


def cleanup():
    for code, room in list(rooms.items()):
        if time.time() - room['updated'] > TTL:
            for player in room['players']:
                if player['sid']:
                    socketio.emit('room_closed', {'message': 'Sala expirada. Crie outra sala.'}, to=player['sid'])
            del rooms[code]


def identity(sid):
    for index_room in rooms.values():
        for index, player in enumerate(index_room['players']):
            if player['sid'] == sid:
                return index_room, index
    return None


def broadcast(room):
    for index, player in enumerate(room['players']):
        if player['connected']:
            socketio.emit('room_state', state_for(room, index), to=player['sid'])


def name(value):
    return (' '.join(value.split())[:32] or 'Jogador') if isinstance(value, str) else 'Jogador'


def player(payload):
    return {'name': name(payload.get('name')), 'token': secrets.token_urlsafe(32),
            'sid': request.sid, 'connected': True}


def guarded(fn):
    def wrapped(data=None):
        with lock:
            cleanup()
            try:
                return fn(data if isinstance(data, dict) else {})
            except InvalidMove as exc:
                return {'ok': False, 'error': str(exc)}
    wrapped.__name__ = fn.__name__
    return wrapped


def current(payload):
    found = identity(request.sid)
    if not found or found[0]['code'] != payload.get('roomCode'):
        raise InvalidMove('Você não pertence a esta sala.')
    return found


@app.get('/')
def index():
    return send_from_directory(BASE, 'index.html')


@app.get('/health')
def health():
    with lock:
        cleanup()
        return jsonify(status='ok', activeRooms=len(rooms))


@app.get('/<path:path>')
def assets(path):
    if path not in {'estilo.css', 'jogo.js', 'online.js', 'vendor/socket.io.min.js'}:
        abort(404)
    return send_from_directory(BASE, path)


@socketio.on('create_game')
@guarded
def create(payload):
    if identity(request.sid):
        raise InvalidMove('Saia da sala atual antes de criar outra.')
    if len(rooms) >= MAX_ROOMS:
        raise InvalidMove('Servidor cheio. Tente novamente mais tarde.')
    requested = payload.get('maxPlayers', 2)
    if type(requested) is not int or requested not in (2, 3, 4):
        raise InvalidMove('Escolha uma sala para 2, 3 ou 4 jogadores.')
    while True:
        code = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(6))
        if code not in rooms:
            break
    first = player(payload)
    room = {
        'code': code, 'players': [first], 'max_players': requested,
        'starter': 0, 'round': 1,
        'scores': {**{i: 0 for i in range(requested)}, 'draws': 0},
        'updated': time.time(), 'revision': 0, 'dealt': False,
        'hands': [[] for _ in range(requested)], 'stock': [], 'board': [],
        'ends': [None, None], 'turn': 0, 'result': None, 'history': [],
        'rematch': [], 'consecutive_passes': 0
    }
    rooms[code] = room
    broadcast(room)
    return {'ok': True, 'roomCode': code, 'token': first['token'], 'maxPlayers': requested}


@socketio.on('join_game')
@guarded
def join(payload):
    code = str(payload.get('roomCode', '')).strip().upper()
    room = rooms.get(code)
    if not room:
        raise InvalidMove('Sala não encontrada ou expirada.')
    existing = identity(request.sid)
    if existing and existing[0] is not room:
        raise InvalidMove('Saia da sala atual antes de entrar em outra.')
    token = payload.get('token')
    match = next((item for item in room['players']
                  if isinstance(token, str) and token.isascii()
                  and secrets.compare_digest(token, item['token'])), None)
    if match:
        old_sid = match['sid']
        if old_sid and old_sid != request.sid:
            socketio.emit('session_replaced', {}, to=old_sid)
        match.update(sid=request.sid, connected=True)
        selected = match
    elif existing:
        selected = room['players'][existing[1]]
    elif len(room['players']) < room['max_players']:
        selected = player(payload)
        room['players'].append(selected)
    else:
        raise InvalidMove('Esta sala já está completa.')
    if len(room['players']) == room['max_players'] and not room['dealt']:
        new_round(room)
        room['dealt'] = True
    room['updated'] = time.time()
    broadcast(room)
    return {'ok': True, 'roomCode': code, 'token': selected['token'],
            'maxPlayers': room['max_players'], 'players': len(room['players'])}


@socketio.on('play_move')
@guarded
def play(payload):
    room, index = current(payload)
    move(room, index, payload)
    room['updated'] = time.time()
    broadcast(room)
    return {'ok': True}


@socketio.on('new_round')
@guarded
def rematch(payload):
    room, index = current(payload)
    if room['result'] is None:
        raise InvalidMove('Termine a rodada atual antes da revanche.')
    if len(room['players']) != room['max_players'] or not all(p['connected'] for p in room['players']):
        raise InvalidMove('Aguarde todos os jogadores reconectarem.')
    if index not in room['rematch']:
        room['rematch'].append(index)
    if len(room['rematch']) == room['max_players']:
        room['starter'] = (room['starter'] + 1) % room['max_players']
        room['round'] += 1
        new_round(room)
        room['dealt'] = True
    room['updated'] = time.time()
    broadcast(room)
    return {'ok': True}


@socketio.on('leave_game')
@guarded
def leave(payload):
    found = identity(request.sid)
    if found:
        room, _ = found
        for item in room['players']:
            if item['sid']:
                socketio.emit('room_closed', {'message': 'Um jogador saiu. A sala foi encerrada.'}, to=item['sid'])
        del rooms[room['code']]
    return {'ok': True}


@socketio.on('disconnect')
def disconnected(reason=None):
    with lock:
        found = identity(request.sid)
        if found:
            room, index = found
            room['players'][index].update(sid=None, connected=False)
            room['updated'] = time.time()
            broadcast(room)


if __name__ == '__main__':
    socketio.run(app, host='0.0.0.0', port=int(os.environ.get('PORT', '5000')),
                 debug=False, allow_unsafe_werkzeug=True)
