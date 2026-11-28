"""Regras autoritativas do dominó duplo-seis para 2 a 4 jogadores individuais."""
import secrets


class InvalidMove(ValueError):
    pass


def new_round(room):
    player_count = len(room['players'])
    tiles = [[a, b] for a in range(7) for b in range(a, 7)]
    secrets.SystemRandom().shuffle(tiles)
    hands = [tiles[i * 7:(i + 1) * 7] for i in range(player_count)]
    stock = tiles[player_count * 7:]
    room.update(hands=hands, stock=stock, board=[], ends=[None, None],
                turn=room['starter'] % player_count, result=None,
                history=[], rematch=[], consecutive_passes=0,
                revision=room.get('revision', 0) + 1)


def can_play(room, tile):
    return not room['board'] or any(number in room['ends'] for number in tile)


def finish(room):
    winner = next((i for i, hand in enumerate(room['hands']) if not hand), None)
    if winner is None:
        if room['stock'] or room['consecutive_passes'] < len(room['players']):
            return
        points = [sum(sum(tile) for tile in hand) for hand in room['hands']]
        minimum = min(points)
        leaders = [i for i, total in enumerate(points) if total == minimum]
        winner = leaders[0] if len(leaders) == 1 else None
    room['result'] = {'winner': winner}
    room['scores'][winner if winner is not None else 'draws'] += 1


def move(room, player, payload):
    player_count = len(room['players'])
    if player_count != room['max_players'] or not room.get('dealt'):
        raise InvalidMove('Aguardando todos os jogadores entrarem na sala.')
    if not all(item['connected'] for item in room['players']):
        raise InvalidMove('Partida pausada: aguarde a reconexão dos jogadores.')
    if room['result'] is not None:
        raise InvalidMove('Esta rodada já terminou.')
    if room['turn'] != player:
        raise InvalidMove('Aguarde sua vez.')
    if type(payload.get('revision')) is not int or payload['revision'] != room['revision']:
        raise InvalidMove('A mesa mudou. Confira a posição atual e tente novamente.')

    action = payload.get('action')
    hand = room['hands'][player]
    if action == 'play':
        index, side = payload.get('index'), payload.get('side')
        if type(index) is not int or not 0 <= index < len(hand) or side not in ('left', 'right'):
            raise InvalidMove('Jogada inválida.')
        tile = list(hand[index])
        if not room['board']:
            room['board'].append(tile)
            room['ends'] = list(tile)
        else:
            end = room['ends'][0 if side == 'left' else 1]
            if end not in tile:
                raise InvalidMove('Esta peça não encaixa na extremidade escolhida.')
            if side == 'left':
                if tile[1] != end:
                    tile.reverse()
                room['board'].insert(0, tile)
                room['ends'][0] = tile[0]
            else:
                if tile[0] != end:
                    tile.reverse()
                room['board'].append(tile)
                room['ends'][1] = tile[1]
        hand.pop(index)
        room['history'].insert(0, f"{room['players'][player]['name']} jogou [{tile[0]}|{tile[1]}].")
        room['turn'] = (player + 1) % player_count
        room['consecutive_passes'] = 0
    elif action == 'draw':
        if not room['stock'] or any(can_play(room, tile) for tile in hand):
            raise InvalidMove('Compre apenas quando não houver encaixe e houver reserva.')
        hand.append(room['stock'].pop())
        room['history'].insert(0, f"{room['players'][player]['name']} comprou uma peça.")
        room['consecutive_passes'] = 0
    elif action == 'pass':
        if any(can_play(room, tile) for tile in hand):
            raise InvalidMove('Você tem uma peça que pode jogar.')
        # Mantém a variante existente: passar é permitido mesmo com reserva disponível.
        room['turn'] = (player + 1) % player_count
        room['consecutive_passes'] += 1
        room['history'].insert(0, f"{room['players'][player]['name']} passou a vez.")
    else:
        raise InvalidMove('Ação inválida.')

    room['history'] = room['history'][:8]
    room['revision'] += 1
    finish(room)


def state_for(room, player):
    players = [{'name': item['name'], 'connected': item['connected'],
                'handCount': len(room['hands'][i])}
               for i, item in enumerate(room['players'])]
    return {
        'roomCode': room['code'], 'you': player, 'round': room['round'],
        'revision': room['revision'], 'maxPlayers': room['max_players'],
        'ready': len(room['players']) == room['max_players'] and room.get('dealt', False) and all(p['connected'] for p in room['players']),
        'hand': room['hands'][player],
        'opponentCount': sum(len(room['hands'][i]) for i in range(len(room['hands'])) if i != player),
        'stockCount': len(room['stock']), 'board': room['board'], 'ends': room['ends'],
        'turn': room['turn'], 'result': room['result'],
        'scores': [room['scores'][i] for i in range(room['max_players'])] + [room['scores']['draws']],
        'history': room['history'], 'rematch': room['rematch'], 'players': players,
        'consecutivePasses': room['consecutive_passes']
    }
