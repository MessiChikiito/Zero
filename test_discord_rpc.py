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
            ("SELECT_VOICE_CHANNEL", {"channel_id": TALK, "navigate": False}),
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


class DiscordChannelListTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_voice_channels_from_every_guild_and_skips_text_channels(self):
        class RPC:
            async def command(self, name, args=None):
                if name == "GET_GUILDS":
                    return {"guilds": [
                        {"id": SERVER, "name": "Los Papus"},
                        {"id": OTHER, "name": "Taller"},
                        {"id": "sin-nombre", "name": ""},
                    ]}
                return {"channels": [
                    {"id": PLAY, "name": "#general", "type": 0},
                    {"id": TALK, "name": "Hablar", "type": 2},
                ]}

        destinations = await discord_rpc._voice_destinations(RPC())
        self.assertEqual(
            [(item.guild, item.channel, item.channel_id) for item in destinations],
            [("Los Papus", "Hablar", TALK), ("Taller", "Hablar", TALK)],
        )

    async def test_join_by_id_skips_the_server_and_channel_lookup(self):
        calls = []

        class RPC:
            selected = None

            async def command(self, name, args=None, **_kwargs):
                calls.append((name, args))
                if name == "GET_SELECTED_VOICE_CHANNEL":
                    return self.selected
                if name == "SELECT_VOICE_CHANNEL":
                    self.selected = {"id": args["channel_id"], "guild_id": OTHER}
                    return self.selected
                return None

        destination = discord_rpc.VoiceDestination(OTHER, "Taller", TALK, "Cocina")
        message, status = await discord_rpc._select_voice_channel(
            RPC(), OTHER, TALK, destination.label, Mock(),
        )
        self.assertEqual(status, "verified")
        self.assertIn("«Cocina» de Taller", message)
        self.assertEqual([name for name, _ in calls], ["GET_SELECTED_VOICE_CHANNEL",
                                                       "SELECT_VOICE_CHANNEL", "GET_SELECTED_VOICE_CHANNEL"])

    def test_channel_list_and_join_need_a_link(self):
        destination = discord_rpc.VoiceDestination(OTHER, "Taller", TALK, "Cocina")
        with patch.object(discord_rpc, "_active_config", return_value=None):
            with self.assertRaisesRegex(discord_rpc.DiscordRPCError, "Vincula Discord"):
                discord_rpc.list_voice_channels(Mock())
            self.assertIsNone(discord_rpc.join_linked_channel(destination, Mock()))


class DiscordTokenErrorTests(unittest.TestCase):
    @staticmethod
    def _rejection(status, error):
        import httpx

        return httpx.Response(status, json={"error": error},
                              request=httpx.Request("POST", discord_rpc._TOKEN_URL))

    def test_invalid_client_points_to_the_public_client_setting(self):
        with patch.object(discord_rpc.httpx, "post", return_value=self._rejection(401, "invalid_client")):
            with self.assertRaisesRegex(discord_rpc.DiscordRPCError, "cliente público"):
                discord_rpc._request_token(APP, grant_type="refresh_token", refresh_token="test-refresh")

    def test_revoked_grant_asks_to_link_discord_again(self):
        with patch.object(discord_rpc.httpx, "post", return_value=self._rejection(400, "invalid_grant")):
            with self.assertRaisesRegex(discord_rpc.DiscordRPCError, "Vuelve a vincular"):
                discord_rpc._request_token(APP, grant_type="refresh_token", refresh_token="test-refresh")


class DiscordRejectedLinkTests(unittest.TestCase):
    def setUp(self):
        discord_rpc._REJECTED = ""
        self.addCleanup(setattr, discord_rpc, "_REJECTED", "")

    def test_auth_rejection_is_not_retried_until_relinking(self):
        expired = {"client_id": APP, "user_id": USER, **TOKEN}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(discord_rpc, "_CONFIG", Path(directory) / "auth.dat"),
            patch.object(discord_rpc, "_load_config", return_value=expired),
            patch.object(discord_rpc, "_save_config") as save,
            patch.object(discord_rpc, "_request_token",
                         side_effect=discord_rpc.DiscordAuthError("Vuelve a vincular Discord.")) as refresh,
        ):
            for _ in range(3):
                with self.assertRaisesRegex(discord_rpc.DiscordRPCError, "Vuelve a vincular"):
                    discord_rpc._active_config(Mock())
        refresh.assert_called_once_with(APP, grant_type="refresh_token", refresh_token="test-refresh")
        save.assert_not_called()

    def test_transient_refresh_error_is_retried(self):
        expired = {"client_id": APP, "user_id": USER, **TOKEN}
        with (
            patch.object(discord_rpc, "_load_config", return_value=expired),
            patch.object(discord_rpc, "_request_token", side_effect=discord_rpc.DiscordRPCError("Sin red.")) as refresh,
        ):
            for _ in range(2):
                with self.assertRaisesRegex(discord_rpc.DiscordRPCError, "Sin red"):
                    discord_rpc._active_config(Mock())
        self.assertEqual(refresh.call_count, 2)

    def test_linking_clears_the_recorded_rejection(self):
        async def setup(config):
            config["user_id"] = USER

        discord_rpc._REJECTED = "Vuelve a vincular Discord."
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(discord_rpc, "_CONFIG", Path(directory) / "auth.dat"),
            patch.object(discord_rpc, "_consent_code", return_value="test-code"),
            patch.object(discord_rpc, "_request_token", return_value=TOKEN),
            patch.object(discord_rpc, "_validate_setup", setup),
        ):
            discord_rpc.link_discord(APP)
        self.assertEqual(discord_rpc._REJECTED, "")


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

    def test_relinking_reuses_the_stored_application_id(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "auth.dat"
            with patch.object(discord_rpc, "_CONFIG", path):
                self.assertEqual(discord_rpc.linked_client_id(), "")
                discord_rpc._save_config({"client_id": APP, "user_id": USER, **TOKEN})
                self.assertEqual(discord_rpc.linked_client_id(), APP)

    def test_unreadable_link_does_not_block_relinking(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "auth.dat"
            path.write_bytes(b"not encrypted")
            with patch.object(discord_rpc, "_CONFIG", path):
                self.assertEqual(discord_rpc.linked_client_id(), "")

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
