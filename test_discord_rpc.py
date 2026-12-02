import asyncio
import base64
import hashlib
import json
import tempfile
import time
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import discord_rpc, discord_routine


APP = "200000000000000001"
USER = "200000000000000002"
SERVER = "200000000000000003"
TALK = "200000000000000004"
PLAY = "200000000000000005"
OTHER = "200000000000000006"
TOKEN = {"access_token": "test-access", "refresh_token": "test-refresh", "expires_at": 123}


class DiscordRPCTests(unittest.IsolatedAsyncioTestCase):
    async def _run_rpc(self, selected=None, *, verified=True):
        requests = []

        async def handle(reader, writer):
            async def receive():
                opcode, size = discord_rpc._HEADER.unpack(await reader.readexactly(8))
                return opcode, await reader.readexactly(size)

            async def send(opcode, data):
                raw = json.dumps(data).encode()
                writer.write(discord_rpc._HEADER.pack(opcode, len(raw)) + raw)
                await writer.drain()

            try:
                opcode, raw = await receive()
                self.assertEqual((opcode, json.loads(raw)), (0, {"v": 1, "client_id": APP}))
                writer.write(discord_rpc._HEADER.pack(3, 0))
                await writer.drain()
                self.assertEqual(await receive(), (4, b""))
                await send(1, {"evt": "READY", "data": {"user": {"id": USER}}})
                current = selected
                while True:
                    opcode, raw = await receive()
                    request = json.loads(raw)
                    cmd = request["cmd"]
                    args = request["args"]
                    requests.append((cmd, args))
                    if cmd == "SELECT_VOICE_CHANNEL":
                        current = {"id": TALK, "guild_id": SERVER} if verified else None
                    responses = {
                        "AUTHENTICATE": {"user": {"id": USER}, "scopes": ["rpc"]},
                        "GET_GUILDS": {"guilds": [{"id": SERVER, "name": "Los Papus"}]},
                        "GET_CHANNELS": {"channels": [
                            {"name": "Hablar", "id": OTHER, "type": 0},
                            {"name": "Hablar", "id": TALK, "type": 2},
                            {"name": "Juegos", "id": PLAY, "type": 2},
                        ]},
                        "GET_SELECTED_VOICE_CHANNEL": current,
                        "SELECT_VOICE_CHANNEL": current,
                    }
                    await send(1, {"evt": "VOICE_STATE_UPDATE", "data": {}})
                    await send(1, {"nonce": request["nonce"], "cmd": cmd, "data": responses[cmd]})
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)

        @asynccontextmanager
        async def connect(client_id):
            address = server.sockets[0].getsockname()
            reader, writer = await asyncio.open_connection(*address)
            try:
                rpc = discord_rpc._DiscordIPC(reader, writer)
                await rpc.handshake(client_id)
                yield rpc
            finally:
                writer.close()
                await writer.wait_closed()

        async with server:
            with patch.object(discord_rpc, "_connect", connect):
                if selected and selected["id"] != TALK:
                    with self.assertRaisesRegex(discord_rpc.DiscordRPCError, "otra llamada"):
                        await discord_rpc._join({**TOKEN, "client_id": APP, "user_id": USER}, "hablar", Mock())
                    status = "blocked"
                else:
                    _, status = await discord_rpc._join(
                        {**TOKEN, "client_id": APP, "user_id": USER}, "hablar", Mock(),
                    )
        return status, requests

    async def test_rpc_joins_and_verifies_without_navigation(self):
        status, requests = await self._run_rpc()
        self.assertEqual(status, "verified")
        self.assertEqual(requests[-2:], [
            ("SELECT_VOICE_CHANNEL", {"channel_id": TALK, "timeout": 7000, "navigate": False, "force": False}),
            ("GET_SELECTED_VOICE_CHANNEL", {}),
        ])

    async def test_rpc_does_not_move_an_existing_call(self):
        status, requests = await self._run_rpc({"id": OTHER})
        self.assertEqual(status, "blocked")
        self.assertNotIn("SELECT_VOICE_CHANNEL", [cmd for cmd, _ in requests])

    async def test_rpc_requires_selected_channel_to_claim_success(self):
        status, requests = await self._run_rpc(verified=False)
        self.assertEqual(status, "unverified")
        self.assertEqual(requests[-1][0], "GET_SELECTED_VOICE_CHANNEL")

    async def test_rpc_refuses_another_discord_account_before_sending_token(self):
        rpc = SimpleNamespace(user_id=OTHER, command=Mock())
        with self.assertRaisesRegex(discord_rpc.DiscordRPCError, "otra cuenta"):
            await discord_rpc._authenticate(rpc, {**TOKEN, "user_id": USER})
        rpc.command.assert_not_called()


class DiscordLinkTests(unittest.TestCase):
    def test_link_uses_pkce_and_stores_credentials_with_dpapi(self):
        async def setup(config):
            config["user_id"] = USER

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(discord_rpc, "_consent_code", return_value="test-code") as consent,
            patch.object(discord_rpc, "_request_token", return_value=TOKEN) as exchange,
            patch.object(discord_rpc, "_validate_setup", setup),
        ):
            path = Path(directory) / "auth.dat"
            with patch.object(discord_rpc, "_CONFIG", path):
                discord_rpc.link_discord(APP)
                self.assertEqual(discord_rpc._load_config(), {"client_id": APP, "user_id": USER, **TOKEN})
                self.assertNotIn(b"test-refresh", path.read_bytes())

        verifier = exchange.call_args.kwargs["code_verifier"]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        consent.assert_called_once_with(APP, challenge)
        self.assertEqual(exchange.call_args.kwargs["code"], "test-code")

    def test_linked_route_skips_the_desktop_even_when_rpc_fails(self):
        with (
            patch.object(discord_routine, "join_linked_discord", side_effect=[
                ("Confirmado", "verified"), discord_rpc.DiscordRPCError("Discord no está disponible."),
            ]),
            patch.object(discord_routine, "_discord_window") as desktop,
            patch.object(discord_routine.autonomy, "stopped", return_value=False),
            patch.object(discord_routine.autonomy, "audit"),
        ):
            self.assertEqual(discord_routine.join_discord_voice("hablar"), ("Confirmado", "verified"))
            self.assertEqual(
                discord_routine.join_discord_voice("hablar"), ("Discord no está disponible.", "blocked"),
            )
        desktop.assert_not_called()

    def test_expired_token_is_rotated_before_join(self):
        async def join(config, name, check_running):
            self.assertEqual(config["access_token"], "updated-access")
            return name, "verified"

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(discord_rpc, "_request_token", return_value={
                "access_token": "updated-access", "refresh_token": "updated-refresh", "expires_at": time.time() + 3600,
            }) as refresh,
            patch.object(discord_rpc, "_join", join),
        ):
            with patch.object(discord_rpc, "_CONFIG", Path(directory) / "auth.dat"):
                discord_rpc._save_config({"client_id": APP, "user_id": USER, **TOKEN})
                self.assertEqual(discord_rpc.join_linked_discord("hablar", Mock()), ("hablar", "verified"))
                self.assertEqual(discord_rpc._load_config()["refresh_token"], "updated-refresh")
        refresh.assert_called_once_with(APP, grant_type="refresh_token", refresh_token="test-refresh")
