"""Atajos globales de Windows para TAS y pulsar para hablar."""

import ctypes
import ctypes.wintypes
import itertools
import queue
import string
import threading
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
        return token, token is not None and self._held_token == token

    @contextmanager
    def change(self, sequence_id, hotkey):
        """Conserva el registro anterior hasta que se guarde el cambio."""
        previous = self._bindings.get(sequence_id)
        if previous and previous[1] == hotkey:
            yield
            return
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
                    token, sequence_id, hotkey, result = self._requests.get(timeout=0.03)
                except queue.Empty:
                    pass
                else:
                    if result.set_running_or_notify_cancel():
                        try:
                            if hotkey:
                                *mods, key = hotkey.split("+")
                                flags = MOD_NOREPEAT | sum(MODIFIERS[mod][0] for mod in mods)
                                vk = (PUSH_TO_TALK_KEYS[key] if sequence_id is PUSH_TO_TALK_ID and not mods
                                      else KEYS[key])
                                success = bool(user32.RegisterHotKey(None, token, flags, vk))
                                if success:
                                    registered[token] = (sequence_id, vk, tuple(MODIFIERS[mod][1] for mod in mods))
                            else:
                                success = bool(user32.UnregisterHotKey(None, token))
                                registered.pop(token, None)
                                pending.discard(token)
                                if self._held_token == token:
                                    self._held_token = None
                            result.set_result(success)
                        except Exception as exc:
                            result.set_exception(exc)

                while user32.PeekMessageW(ctypes.byref(message), None, WM_HOTKEY, WM_HOTKEY, 1):
                    token = message.wParam
                    if token in registered:
                        sequence_id, _, _ = registered[token]
                        if sequence_id is PUSH_TO_TALK_ID:
                            self._held_token = token
                        else:
                            pending.add(token)
                if self._held_token is not None:
                    _, vk, modifiers = registered[self._held_token]
                    if not all(user32.GetAsyncKeyState(key) & 0x8000 for key in (vk, *modifiers)):
                        self._held_token = None
                for token in tuple(pending):
                    sequence_id, vk, _ = registered[token]
                    # Suelta los modificadores físicos antes de que TAS inyecte sus teclas.
                    if not any(user32.GetAsyncKeyState(key) & 0x8000 for key in (vk, 0x10, 0x11, 0x12)):
                        pending.remove(token)
                        self._on_hotkey(sequence_id, token)
        finally:
            self._held_token = None
            for token in registered:
                user32.UnregisterHotKey(None, token)
