import unittest

import server
from online_game import can_play


class ConfigurableRoomTests(unittest.TestCase):
    def setUp(self):
        server.rooms.clear()
        self.clients = [server.socketio.test_client(server.app) for _ in range(5)]

    def tearDown(self):
        for client in self.clients:
            if client.is_connected():
                client.disconnect()

    def create(self, count):
        return self.clients[0].emit('create_game', {'name': 'Host', 'maxPlayers': count}, callback=True)

    def join(self, index, code):
        return self.clients[index].emit('join_game', {'roomCode': code, 'name': f'Jogador {index}'}, callback=True)

    def test_four_players_are_dealt_only_when_room_is_full(self):
        created = self.create(4)
        self.assertTrue(created['ok'])
        room = server.rooms[created['roomCode']]
        self.assertEqual(room['hands'], [[], [], [], []])
        self.assertFalse(room['dealt'])
        for index in (1, 2):
            self.assertTrue(self.join(index, created['roomCode'])['ok'])
            self.assertFalse(room['dealt'])
        joined = self.join(3, created['roomCode'])
        self.assertTrue(joined['ok'])
        self.assertTrue(room['dealt'])
        self.assertEqual([len(hand) for hand in room['hands']], [7, 7, 7, 7])
        self.assertEqual(len(room['stock']), 0)
        self.assertTrue(all(state['ready'] for state in [
            server.state_for(room, index) for index in range(4)
        ]))

    def test_three_players_leave_seven_tiles_in_stock(self):
        created = self.create(3)
        for index in (1, 2):
            self.assertTrue(self.join(index, created['roomCode'])['ok'])
        room = server.rooms[created['roomCode']]
        self.assertEqual([len(hand) for hand in room['hands']], [7, 7, 7])
        self.assertEqual(len(room['stock']), 7)

    def test_two_player_default_is_backward_compatible(self):
        created = self.clients[0].emit('create_game', {'name': 'Host'}, callback=True)
        self.assertEqual(created['maxPlayers'], 2)
        self.assertTrue(self.join(1, created['roomCode'])['ok'])
        room = server.rooms[created['roomCode']]
        self.assertEqual([len(hand) for hand in room['hands']], [7, 7])
        self.assertEqual(len(room['stock']), 14)

    def test_turn_order_cycles_through_four_players(self):
        created = self.create(4)
        for index in (1, 2, 3):
            self.join(index, created['roomCode'])
        room = server.rooms[created['roomCode']]
        for player in range(4):
            self.assertEqual(room['turn'], player)
            hand = room['hands'][player]
            index = next((i for i, tile in enumerate(hand) if can_play(room, tile)), None)
            action = 'play' if index is not None else 'pass'
            payload = {'roomCode': created['roomCode'], 'revision': room['revision'], 'action': action}
            if action == 'play':
                payload.update(index=index, side='left' if not room['board'] or room['ends'][0] in hand[index] else 'right')
            response = self.clients[player].emit('play_move', payload, callback=True)
            self.assertTrue(response['ok'])
            self.assertEqual(room['turn'], (player + 1) % 4)

    def test_full_room_rejects_fifth_player(self):
        created = self.create(4)
        for index in (1, 2, 3):
            self.join(index, created['roomCode'])
        response = self.clients[4].emit('join_game', {'roomCode': created['roomCode'], 'name': 'Fifth'}, callback=True)
        self.assertFalse(response['ok'])
        self.assertIn('completa', response['error'])

    def test_invalid_capacity_is_rejected(self):
        for invalid in (1, 5, '4', True, None):
            response = self.clients[0].emit('create_game', {'maxPlayers': invalid}, callback=True)
            self.assertFalse(response['ok'])


if __name__ == '__main__':
    unittest.main()
