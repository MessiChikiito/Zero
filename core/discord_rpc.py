"""Control de voz mediante Discord RPC y autorización OAuth2 local."""

from __future__ import annotations

import asyncio
import base64
import ctypes
import hashlib
import json
import os
import queue
import re
import secrets
import struct
import tempfile
import time
import webbrowser
from contextlib import asynccontextmanager
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Lock
from typing import NamedTuple
from urllib.parse import parse_qs, urlencode, urlsplit
import httpx

from core.voice_intent import DISCORD_CHANNELS, normalize

_CONFIG = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "discord-rpc-v1.dat"
_PORT = 8766
_CALLBACK = f"http://127.0.0.1:{_PORT}/callback"
_TOKEN_URL = "https://discord.com/api/v10/oauth2/token"
_HEADER = struct.Struct("<II")
_MAX_FRAME = 8 * 1024 * 1024
_TOKEN_LOCK = Lock()
_REJECTED = ""


class DiscordRPCError(RuntimeError):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class DiscordAuthError(DiscordRPCError):
    """Discord rechazó la autorización; solo se arregla volviendo a vincular."""


class VoiceDestination(NamedTuple):
    guild_id: str
    guild: str
    channel_id: str
    channel: str

    @property
    def label(self) -> str:
        return f"«{self.channel}» de {self.guild}"


def _is_id(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{17,20}", value) is not None


def _save_config(config):
    import pywintypes
    import win32crypt

    try:
        encrypted = win32crypt.CryptProtectData(
            json.dumps(config).encode(), "Zero Discord RPC", None, None, None, 1,
        )
    except pywintypes.error:
        raise DiscordRPCError("Windows no pudo proteger la autorización de Discord.") from None
    _CONFIG.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=_CONFIG.parent, delete=False) as file:
        file.write(encrypted)
        temporary = Path(file.name)
    try:
        temporary.replace(_CONFIG)
    finally:
        temporary.unlink(missing_ok=True)


def _load_config():
    import pywintypes
    import win32crypt

    try:
        encrypted = _CONFIG.read_bytes()
        _, decoded = win32crypt.CryptUnprotectData(encrypted, None, None, None, 1)
        config = json.loads(decoded)
        if not (
            _is_id(config["client_id"]) and _is_id(config["user_id"])
            and isinstance(config["access_token"], str) and config["access_token"]
            and isinstance(config["refresh_token"], str) and config["refresh_token"]
            and type(config["expires_at"]) in {int, float}
        ):
            raise ValueError
        return config
    except FileNotFoundError:
        return None
    except (OSError, pywintypes.error, TypeError, KeyError, ValueError):
        raise DiscordRPCError("No pude leer la autorización. Vuelve a vincular Discord en Configuración.") from None


def _verify_pipe_peer(transport):
    import pywintypes
    import win32api
    import win32con
    import win32process

    handle = transport.get_extra_info("pipe")
    if handle is None:
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    query = kernel32.GetNamedPipeServerProcessId
    query.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG))
    query.restype = wintypes.BOOL
    pid = wintypes.ULONG()
    if not query(handle.fileno(), ctypes.byref(pid)):
        return False
    try:
        process = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid.value)
        try:
            executable = Path(win32process.GetModuleFileNameEx(process, 0))
        finally:
            process.Close()
    except pywintypes.error:
        return False
    install_root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Discord"
    return (
        executable.name.casefold() == "discord.exe"
        and executable.parent.name.casefold().startswith("app-")
        and executable.parent.parent == install_root
    )


class _DiscordIPC:
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.user_id = None

    async def _send(self, opcode, payload):
        data = json.dumps(payload, separators=(",", ":")).encode()
        self.writer.write(_HEADER.pack(opcode, len(data)) + data)
        await self.writer.drain()

    async def _read(self):
        while True:
            opcode, length = _HEADER.unpack(await self.reader.readexactly(_HEADER.size))
            if length > _MAX_FRAME:
                raise DiscordRPCError("Discord envió una respuesta demasiado grande.")
            raw = await self.reader.readexactly(length)
            if opcode == 3:
                self.writer.write(_HEADER.pack(4, length) + raw)
                await self.writer.drain()
                continue
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise DiscordRPCError("Discord devolvió una respuesta RPC inválida.")
            if opcode == 2:
                raise DiscordRPCError("Discord cerró la conexión RPC.", payload.get("code"))
            if opcode != 1:
                raise DiscordRPCError("Discord devolvió una trama RPC inesperada.")
            return payload

    async def handshake(self, client_id):
        async with asyncio.timeout(4):
            await self._send(0, {"v": 1, "client_id": client_id})
            response = await self._read()
        if response.get("evt") != "READY":
            raise DiscordRPCError("Discord rechazó iniciar RPC. Revisa el ID y el acceso de la aplicación.")
        self.user_id = (response.get("data") or {}).get("user", {}).get("id")
        if not _is_id(self.user_id):
            raise DiscordRPCError("Inicia sesión en Discord de escritorio para usar RPC.")

    async def command(self, command, args=None, *, wait=5):
        nonce = secrets.token_hex(16)
        async with asyncio.timeout(wait):
            await self._send(1, {"cmd": command, "args": args or {}, "nonce": nonce})
            while True:
                response = await self._read()
                if response.get("nonce") != nonce:
                    continue
                if response.get("evt") == "ERROR":
                    code = (response.get("data") or {}).get("code")
                    raise DiscordRPCError(f"Discord rechazó {command} (código {code}).", code)
                if response.get("cmd") != command:
                    raise DiscordRPCError("Discord respondió con un comando RPC inesperado.")
                return response.get("data")


@asynccontextmanager
async def _connect(client_id):
    if os.name != "nt":
        raise DiscordRPCError("La integración RPC de Zero requiere Windows.")
    loop = asyncio.get_running_loop()
    for index in range(10):
        reader = asyncio.StreamReader()
        try:
            transport, protocol = await asyncio.wait_for(
                loop.create_pipe_connection(
                    lambda: asyncio.StreamReaderProtocol(reader),
                    rf"\\.\pipe\discord-ipc-{index}",
                ),
                timeout=0.4,
            )
        except (OSError, TimeoutError):
            continue
        writer = asyncio.StreamWriter(transport, protocol, reader, loop)
        try:
            if not _verify_pipe_peer(transport):
                continue
            rpc = _DiscordIPC(reader, writer)
            await rpc.handshake(client_id)
            yield rpc
            return
        except (asyncio.IncompleteReadError, OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
            raise DiscordRPCError("Discord no completó la solicitud RPC.") from exc
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=1)
            except (OSError, TimeoutError):
                pass
    raise DiscordRPCError("Abre Discord de escritorio y vuelve a pedir el canal.")


def _request_token(client_id, **grant):
    try:
        response = httpx.post(
            _TOKEN_URL, data={"client_id": client_id, **grant}, timeout=8, follow_redirects=False,
        )
        response.raise_for_status()
        if len(response.content) > 64_000:
            raise ValueError
        token = response.json()
        if not (
            "rpc" in token["scope"].split()
            and isinstance(token["access_token"], str) and token["access_token"]
            and isinstance(token["refresh_token"], str) and token["refresh_token"]
            and int(token["expires_in"]) > 0
        ):
            raise ValueError
    except httpx.HTTPStatusError as exc:
        try:
            error = str(exc.response.json().get("error", ""))
        except (ValueError, TypeError, AttributeError):
            error = ""
        if error == "invalid_client":
            hint = ("Discord ya no reconoce esta aplicación como cliente público. "
                    "Activa Public Client en el portal o vuelve a vincular con un Application ID válido.")
        elif 400 <= exc.response.status_code < 500:
            hint = "La autorización caducó o fue revocada. Vuelve a vincular Discord en Configuración."
        else:
            hint = "Inténtalo de nuevo cuando Discord esté disponible."
        message = f"Discord rechazó la autorización OAuth2. {hint}"
        raise (DiscordAuthError if 400 <= exc.response.status_code < 500 else DiscordRPCError)(message) from None
    except (httpx.RequestError, OSError, ValueError, KeyError, AttributeError, TypeError):
        raise DiscordRPCError("No pude obtener una autorización RPC válida de Discord.") from None
    return {
        "access_token": token["access_token"], "refresh_token": token["refresh_token"],
        "expires_at": time.time() + int(token["expires_in"]),
    }


def _consent_code(client_id, challenge):
    state = secrets.token_urlsafe(32)
    result = queue.SimpleQueue()

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, *_args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            valid = url.path == "/callback" and params.get("state") == [state]
            issuer = params.get("iss", ["https://discord.com"])
            valid = valid and issuer == ["https://discord.com"]
            if valid and result.empty():
                result.put(params.get("code", [""])[0])
            self.send_response(200 if valid else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            message = "Vuelve a Zero para ver el resultado." if valid else "Solicitud no válida."
            self.wfile.write(message.encode())

    try:
        server = HTTPServer(("127.0.0.1", _PORT), Callback)
    except OSError:
        raise DiscordRPCError("El puerto local 8766 está ocupado. Cierra el otro proceso de vinculación.") from None
    with server:
        server.timeout = 0.5
        params = urlencode({
            "client_id": client_id, "response_type": "code", "scope": "rpc",
            "redirect_uri": _CALLBACK, "state": state, "prompt": "consent",
            "code_challenge": challenge, "code_challenge_method": "S256",
        })
        if not webbrowser.open(f"https://discord.com/oauth2/authorize?{params}"):
            raise DiscordRPCError("No pude abrir el navegador para autorizar Discord.")
        deadline = time.monotonic() + 120
        while result.empty() and time.monotonic() < deadline:
            server.handle_request()
        code = result.get_nowait() if not result.empty() else ""
    if not code:
        raise DiscordRPCError("La autorización de Discord fue cancelada o caducó.")
    return code


async def _authenticate(rpc, config):
    if rpc.user_id != config["user_id"]:
        raise DiscordRPCError("Discord está abierto con otra cuenta. Usa la cuenta vinculada a Zero.")
    try:
        granted = await rpc.command("AUTHENTICATE", {"access_token": config["access_token"]})
    except DiscordRPCError as exc:
        if exc.code in {4006, 4009}:
            raise DiscordRPCError("La autorización RPC ya no es válida. Vuelve a vincular Discord.") from None
        raise
    if not granted or granted.get("user", {}).get("id") != config["user_id"] or "rpc" not in granted.get("scopes", []):
        raise DiscordRPCError("Discord no confirmó la autorización de la cuenta activa.")


async def _voice_channels(rpc):
    guilds = (await rpc.command("GET_GUILDS"))["guilds"]
    matches = [guild for guild in guilds if normalize(guild.get("name", "")) == "los papus"]
    if len(matches) != 1 or not _is_id(matches[0].get("id")):
        raise DiscordRPCError("Discord no identificó un único servidor Los Papus para la cuenta vinculada.")
    guild_id = matches[0]["id"]
    channels = (await rpc.command("GET_CHANNELS", {"guild_id": guild_id}))["channels"]
    return guild_id, channels


def _resolve_channel(channels, name):
    matches = [channel for channel in channels
               if channel.get("type") == 2 and normalize(channel.get("name", "")) == name]
    if len(matches) != 1 or not _is_id(matches[0].get("id")):
        raise DiscordRPCError(f"Discord no identificó un único canal de voz «{name.title()}» en Los Papus.")
    return matches[0]["id"]


async def _validate_setup(config):
    async with _connect(config["client_id"]) as rpc:
        config["user_id"] = rpc.user_id
        await _authenticate(rpc, config)
        _, channels = await _voice_channels(rpc)
        for name in DISCORD_CHANNELS:
            _resolve_channel(channels, name)


def linked_client_id():
    """Application ID del vínculo guardado, para no volver a escribirlo al revincular."""
    try:
        config = _load_config()
    except DiscordRPCError:
        return ""
    return config["client_id"] if config else ""


def link_discord(client_id):
    """Autoriza y valida ambos destinos sin entrar a una llamada."""
    if not _is_id(client_id):
        raise DiscordRPCError("Pega el Application ID numérico del portal de Discord.")
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    code = _consent_code(client_id, challenge)
    tokens = _request_token(
        client_id, grant_type="authorization_code", code=code,
        code_verifier=verifier, redirect_uri=_CALLBACK,
    )
    config = {"client_id": client_id, **tokens}
    asyncio.run(_validate_setup(config))
    global _REJECTED
    with _TOKEN_LOCK:
        _save_config(config)
        _REJECTED = ""


async def _select_voice_channel(rpc, guild_id, target, label, check_running):
    selected = await rpc.command("GET_SELECTED_VOICE_CHANNEL")
    if selected:
        if selected.get("id") == target:
            return f"Ya estás en {label}.", "verified"
        raise DiscordRPCError("Ya estás en otra llamada de Discord. Sal de esa llamada antes de pedir este canal.")
    check_running()
    unverified = (
        f"No pude confirmar la conexión a {label} en Discord.",
        "unverified",
    )
    try:
        await rpc.command("SELECT_VOICE_CHANNEL", {
            "channel_id": target, "navigate": False,
        }, wait=9)
    except DiscordRPCError as exc:
        if exc.code == 5003:
            raise DiscordRPCError("Discord indicó que ya hay otra llamada activa.") from None
        raise
    except (asyncio.IncompleteReadError, OSError, ValueError):
        return unverified
    try:
        selected = await rpc.command("GET_SELECTED_VOICE_CHANNEL")
    except (DiscordRPCError, asyncio.IncompleteReadError, OSError, ValueError):
        return unverified
    if selected and selected.get("id") == target and selected.get("guild_id", guild_id) == guild_id:
        return f"Discord confirmó la conexión a {label}.", "verified"
    return unverified


async def _join(config, name, check_running):
    async with _connect(config["client_id"]) as rpc:
        await _authenticate(rpc, config)
        guild_id, channels = await _voice_channels(rpc)
        target = _resolve_channel(channels, name)
        return await _select_voice_channel(
            rpc, guild_id, target, f"«{name.title()}» de Los Papus", check_running,
        )


async def _voice_destinations(rpc):
    guilds = (await rpc.command("GET_GUILDS")).get("guilds") or []
    destinations = []
    for guild in guilds:
        guild_id = guild.get("id")
        guild_name = " ".join(str(guild.get("name") or "").split())
        if not _is_id(guild_id) or not guild_name:
            continue
        try:
            response = await rpc.command("GET_CHANNELS", {"guild_id": guild_id})
        except DiscordRPCError:
            # Un servidor sin acceso no debe tumbar la lista completa.
            continue
        for channel in response.get("channels") or []:
            channel_id = channel.get("id")
            channel_name = " ".join(str(channel.get("name") or "").split())
            if channel.get("type") != 2 or not _is_id(channel_id) or not channel_name:
                continue
            destinations.append(VoiceDestination(guild_id, guild_name, channel_id, channel_name))
    return tuple(sorted(destinations, key=lambda item: (normalize(item.guild), normalize(item.channel))))


async def _join_destination(config, destination, check_running):
    async with _connect(config["client_id"]) as rpc:
        await _authenticate(rpc, config)
        return await _select_voice_channel(
            rpc, destination.guild_id, destination.channel_id, destination.label, check_running,
        )


def _active_config(check_running):
    global _REJECTED
    with _TOKEN_LOCK:
        config = _load_config()
        if config is None:
            return None
        if _REJECTED:
            raise DiscordRPCError(_REJECTED)
        check_running()
        if config["expires_at"] <= time.time() + 60:
            try:
                config.update(_request_token(
                    config["client_id"], grant_type="refresh_token", refresh_token=config["refresh_token"],
                ))
            except DiscordAuthError as exc:
                _REJECTED = str(exc)
                raise
            _save_config(config)
    return config


def join_linked_discord(name, check_running):
    """Devuelve None si todavía no se ha vinculado una aplicación."""
    config = _active_config(check_running)
    return asyncio.run(_join(config, name, check_running)) if config is not None else None


def list_voice_channels(check_running) -> tuple[VoiceDestination, ...]:
    """Canales de voz de todos los servidores de la cuenta vinculada."""
    config = _active_config(check_running)
    if config is None:
        raise DiscordRPCError("Vincula Discord en Configuración para ver los canales de voz.")

    async def run():
        async with _connect(config["client_id"]) as rpc:
            await _authenticate(rpc, config)
            check_running()
            return await _voice_destinations(rpc)

    return asyncio.run(run())


def join_linked_channel(destination: VoiceDestination, check_running):
    """Devuelve None si todavía no se ha vinculado una aplicación."""
    config = _active_config(check_running)
    return asyncio.run(_join_destination(config, destination, check_running)) if config is not None else None


async def _leave(config, check_running):
    async with _connect(config["client_id"]) as rpc:
        await _authenticate(rpc, config)
        if not await rpc.command("GET_SELECTED_VOICE_CHANNEL"):
            return "No estás en una llamada de Discord.", "not_connected"
        check_running()
        await rpc.command("SELECT_VOICE_CHANNEL", {"channel_id": None, "navigate": False})
        for _ in range(12):
            if not await rpc.command("GET_SELECTED_VOICE_CHANNEL"):
                return "Discord confirmó que saliste de la llamada.", "verified"
            await asyncio.sleep(0.15)
        return "No pude confirmar que salieras de la llamada.", "unverified"


def leave_linked_discord(check_running):
    config = _active_config(check_running)
    if config is None:
        return "Vincula Discord para salir de la llamada por voz.", "not_linked"
    return asyncio.run(_leave(config, check_running))
