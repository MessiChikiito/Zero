"""Atajos globales de Windows para TAS y pulsar para hablar."""

import ctypes
import ctypes.wintypes
import itertools
import queue
import string
import threading
import time
from concurrent.futures import Future, TimeoutError
from contextlib import contextmanager


MODIFIERS = {"Ctrl": (0x0002, 0x11), "Alt": (0x0001, 0x12), "Shift": (0x0004, 0x10)}
KEYS = {key: ord(key) for key in string.ascii_uppercase + string.digits}
KEYS.update({f"F{i}": 0x6F + i for i in range(1, 12) if i != 8})
PUSH_TO_TALK_KEYS = {key: vk for key, vk in KEYS.items() if len(key) > 1}
PUSH_TO_TALK_KEYS["Suprimir"] = 0x2E
RESERVED = {"Ctrl+Alt+Z", "Ctrl+Shift+Z", "Alt+F4"}
WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
PUSH_TO_TALK_ID = object()
# Pulsar para hablar no se registra en Windows: se sondea la tecla para que
# siga funcionando normalmente en el resto de aplicaciones.
POLL_IDLE = 0.03
POLL_PUSH = 0.008
# Un toque normal (borrar texto con Suprimir) no debe abrir el dictado.
MIN_HOLD = 0.15
KEY_DOWN = 0x8000


def normalize_hotkey(text, *, push_to_talk=False):
    if not text.strip():
        return ""
    *modifiers, key = [part.strip().title() for part in text.split("+")]
    if push_to_talk and key in {"Del", "Delete", "Supr"}:
        key = "Suprimir"
    single_key = push_to_talk and not modifiers and key in PUSH_TO_TALK_KEYS
    if (not (single_key or (key in KEYS and {"Ctrl", "Alt"}.intersection(modifiers)))
            or len(set(modifiers)) != len(modifiers) or set(modifiers) - MODIFIERS.keys()):
        if push_to_talk:
            raise ValueError("Elige Suprimir, F1–F11 (excepto F8) o una combinación con Ctrl o Alt.")
        raise ValueError("Usa Ctrl o Alt, con Shift opcional, y una letra, número o tecla F1–F11 (excepto F8).")
    hotkey = "+".join([mod for mod in MODIFIERS if mod in modifiers] + [key])
    if hotkey in RESERVED:
        raise ValueError(f"{hotkey} es un atajo reservado.")
    return hotkey


class TASHotkeys:
    def __init__(self, on_hotkey):
        self._on_hotkey = on_hotkey
        self._bindings = {}
        self._requests = queue.Queue()
        self._ids = itertools.count(1)
        self._held_token = None
        self._pressed_at = 0.0
        self._push = None
        self._push_lock = threading.Lock()
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._listen, name="zero-tas-hotkeys", daemon=True)
        self._thread.start()

    def active(self, sequence_id, hotkey):
        return self._bindings.get(sequence_id, (None, None))[1] == hotkey

    def matches(self, sequence_id, token, hotkey):
        return bool(hotkey) and self._bindings.get(sequence_id) == (token, hotkey)

    def push_to_talk_state(self):
        binding = self._bindings.get(PUSH_TO_TALK_ID)
        token = binding[0] if binding else None
        if token is None:
            return None, False
        with self._push_lock:
            held = self._held_token == token and time.monotonic() - self._pressed_at >= MIN_HOLD
        return token, held

    @contextmanager
    def change(self, sequence_id, hotkey):
        """Conserva el registro anterior hasta que se guarde el cambio."""
        previous = self._bindings.get(sequence_id)
        if previous and previous[1] == hotkey:
            yield
            return
        # Pulsar para hablar ya no lo registra Windows: el choque se evita aquí.
        if hotkey and any(other != sequence_id and bound == hotkey
                          for other, (_, bound) in self._bindings.items()):
            raise ValueError(f"{hotkey} ya está en uso por otro atajo.")
        token = None
        if hotkey:
            token = next(self._ids)
            if not self._request(token, sequence_id, hotkey):
                raise ValueError(f"{hotkey} no está disponible. Elige otra combinación.")
        try:
            yield
        except BaseException:
            if token is not None:
                self._request(token)
            raise
        if token is None:
            self._bindings.pop(sequence_id, None)
        else:
            self._bindings[sequence_id] = (token, hotkey)
        if previous:
            self._request(previous[0])

    def close(self):
        self._closed.set()
        self._thread.join(timeout=1)

    def _request(self, token, sequence_id=None, hotkey=""):
        if self._closed.is_set() or not self._thread.is_alive():
            raise ValueError("El servicio de atajos de Windows no está disponible.")
        result = Future()
        self._requests.put((token, sequence_id, hotkey, result))
        try:
            return result.result(timeout=1)
        except TimeoutError:
            if result.cancel():
                raise ValueError("Windows no respondió al configurar el atajo.") from None
            return result.result()

    def _listen(self):
        user32 = ctypes.windll.user32
        message = ctypes.wintypes.MSG()
        registered = {}
        pending = set()
        try:
            while not self._closed.is_set():
                try:
                    timeout = POLL_PUSH if self._push is not None else POLL_IDLE
                    token, sequence_id, hotkey, result = self._requests.get(timeout=timeout)
                except queue.Empty:
                    pass
                else:
                    if result.set_running_or_notify_cancel():
                        try:
                            if hotkey and sequence_id is PUSH_TO_TALK_ID:
                                *mods, key = hotkey.split("+")
                                vk = (PUSH_TO_TALK_KEYS[key] if not mods else KEYS[key])
                                with self._push_lock:
                                    self._push = (token, vk, tuple(MODIFIERS[mod][1] for mod in mods))
                                    self._held_token = None
                                    self._pressed_at = 0.0
                                success = True
                            elif hotkey:
                                *mods, key = hotkey.split("+")
                                flags = MOD_NOREPEAT | sum(MODIFIERS[mod][0] for mod in mods)
                                success = bool(user32.RegisterHotKey(None, token, flags, KEYS[key]))
                                if success:
                                    registered[token] = (sequence_id, KEYS[key],
                                                         tuple(MODIFIERS[mod][1] for mod in mods))
                            else:
                                success = bool(user32.UnregisterHotKey(None, token))
                                registered.pop(token, None)
                                pending.discard(token)
                                if self._held_token == token:
                                    self._held_token = None
                                with self._push_lock:
                                    if self._push is not None and self._push[0] == token:
                                        self._push = None
                            result.set_result(success)
                        except Exception as exc:
                            result.set_exception(exc)

                self._poll_push_to_talk(user32)
                while user32.PeekMessageW(ctypes.byref(message), None, WM_HOTKEY, WM_HOTKEY, 1):
                    token = message.wParam
                    if token in registered:
                        sequence_id, _, _ = registered[token]
                        pending.add(token)
                for token in tuple(pending):
                    sequence_id, vk, _ = registered[token]
                    # Suelta los modificadores físicos antes de que TAS inyecte sus teclas.
                    if not any(user32.GetAsyncKeyState(key) & 0x8000 for key in (vk, 0x10, 0x11, 0x12)):
                        pending.remove(token)
                        self._on_hotkey(sequence_id, token)
        finally:
            with self._push_lock:
                self._push = None
                self._held_token = None
                self._pressed_at = 0.0
            for token in registered:
                user32.UnregisterHotKey(None, token)

    def _poll_push_to_talk(self, user32):
        """Sondea la tecla sin reservarla: la tecla sigue funcionando en Windows."""
        push = self._push
        if push is None:
            return
        token, vk, modifiers = push
        with self._push_lock:
            if self._held_token == token:
                if not user32.GetAsyncKeyState(vk) & KEY_DOWN:
                    self._held_token = None
            elif (user32.GetAsyncKeyState(vk) & KEY_DOWN
                    and all(user32.GetAsyncKeyState(key) & KEY_DOWN for key in modifiers)):
                self._held_token = token
                self._pressed_at = time.monotonic()
