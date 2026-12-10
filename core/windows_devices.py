"""Controles de la webcam externa y el dispositivo de captura predeterminado."""

import base64
import ctypes
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from threading import Lock
from xml.etree import ElementTree

from tools import autonomy


_MICROPHONE_LOCK = Lock()
_CAMERA_LOCK = Lock()
_OUTPUT_LOCK = Lock()
_AUDIO_OUTPUTS = {
    "monitor": "ZERO_AUDIO_OUTPUT_MONITOR",
    "audifonos": "ZERO_AUDIO_OUTPUT_HEADPHONES",
    "pc": "ZERO_AUDIO_OUTPUT_PC",
}
_DN_NEED_RESTART = 0x00000100
_CAMERA_RESTART = "Windows tiene un reinicio pendiente para la webcam externa.", "reboot_required"
_CAMERA_CONTROL = Path(__file__).with_name("webcam_port.ps1")
_WEBCAM_INSTANCE_PREFIX = "usb\\vid_32e6&pid_d412&mi_00\\"
_PRESENT_USB_IDS = 0x101  # CM_GETIDLIST_FILTER_ENUMERATOR | CM_GETIDLIST_FILTER_PRESENT
_CR_BUFFER_SMALL = 0x1A


def _camera_instance():
    cfg = ctypes.windll.cfgmgr32
    enumerator = ctypes.c_wchar_p("USB")
    for _ in range(2):
        size = ctypes.c_ulong()
        code = cfg.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), enumerator, _PRESENT_USB_IDS)
        if code:
            break
        buffer = ctypes.create_unicode_buffer(size.value)
        code = cfg.CM_Get_Device_ID_ListW(enumerator, buffer, size, _PRESENT_USB_IDS)
        if code == 0:
            matches = [instance for instance in buffer[:].split("\0")
                       if instance.casefold().startswith(_WEBCAM_INSTANCE_PREFIX)]
            return matches[0] if len(matches) == 1 else None
        if code != _CR_BUFFER_SMALL:
            break
    raise RuntimeError(f"No pude consultar la webcam en Windows (código {code}).")


def _camera_state(instance):
    cfg = ctypes.windll.cfgmgr32
    device = ctypes.c_ulong()
    status = ctypes.c_ulong()
    problem = ctypes.c_ulong()
    if cfg.CM_Locate_DevNodeW(ctypes.byref(device), ctypes.c_wchar_p(instance), 0):
        return None, False
    if cfg.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(problem), device, 0):
        return None, False
    return problem.value, bool(status.value & _DN_NEED_RESTART)


def _run_camera_command(instance, enabled):
    import pythoncom
    import win32con
    import win32event
    import win32process
    from win32com.shell import shell, shellcon

    expected_id = instance.replace("'", "''")
    enable_flag = "$true" if enabled else "$false"
    script = f"$ExpectedCamera = '{expected_id}'\n$EnableCamera = {enable_flag}\n"
    script += _CAMERA_CONTROL.read_text(encoding="utf-8")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    program = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    pythoncom.CoInitialize()
    try:
        handle = shell.ShellExecuteEx(
            fMask=shellcon.SEE_MASK_NOCLOSEPROCESS, lpVerb="runas", lpFile=str(program),
            lpParameters=subprocess.list2cmdline(("-NoProfile", "-NonInteractive", "-EncodedCommand", encoded)),
            nShow=win32con.SW_HIDE,
        )["hProcess"]
        try:
            win32event.WaitForSingleObject(handle, win32event.INFINITE)
            return win32process.GetExitCodeProcess(handle)
        finally:
            handle.Close()
    finally:
        pythoncom.CoUninitialize()


def _camera_blocker(instance, started):
    import pywintypes
    import win32evtlog

    timestamp = started.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    xpath = ("*[System[Provider[@Name='Microsoft-Windows-Kernel-PnP'] and EventID=225 "
             f"and TimeCreated[@SystemTime >= '{timestamp}']]]")
    try:
        query = win32evtlog.EvtQuery("System", win32evtlog.EvtQueryChannelPath |
                                     win32evtlog.EvtQueryReverseDirection, xpath)
        for event in win32evtlog.EvtNext(query, 16):
            data = ElementTree.fromstring(win32evtlog.EvtRender(event, win32evtlog.EvtRenderEventXml))
            fields = {item.attrib["Name"]: item.text for item in data.findall(".//{*}EventData/{*}Data")}
            if ((fields.get("DeviceInstance") or "").casefold() == instance.casefold()
                    and fields.get("ProcessName")):
                return PureWindowsPath(fields["ProcessName"]).name
    except pywintypes.error:
        pass
    return None


def _camera(enabled):
    import pywintypes

    instance = _camera_instance()
    if instance is None:
        return "No encontré una única webcam externa Web Camera.", "no_camera"
    expected = 0 if enabled else 22
    success = ("Webcam externa activada." if enabled else "Webcam externa desactivada."), "verified"
    problem, needs_restart = _camera_state(instance)
    if problem == expected and not needs_restart:
        return success
    retry_discord = not enabled
    while not autonomy.stopped():
        started = datetime.now(timezone.utc)
        try:
            code = _run_camera_command(instance, enabled)
        except pywintypes.error as exc:
            if exc.winerror in (5, 1223):
                return f"Windows no concedió el permiso para cambiar la webcam (código {exc.winerror}).", "permission"
            return f"Windows no pudo iniciar el control de la webcam (código {exc.winerror}).", "unverified"
        problem, needs_restart = _camera_state(instance)
        if code == 0 and problem != expected and not needs_restart:
            for _ in range(10):
                time.sleep(0.15)
                problem, needs_restart = _camera_state(instance)
                if problem == expected or needs_restart:
                    break
        if problem == expected and not needs_restart:
            return success
        app = _camera_blocker(instance, started) if code != 0 else None
        if retry_discord and app and app.casefold() == "discord.exe":
            from core.discord_routine import share_discord_screen

            retry_discord = False
            _, status = share_discord_screen(call_action="camera_off")
            if status == "verified":
                continue
        if app:
            return f"{app} bloqueó la webcam (código {code}).", "camera_in_use"
        if code >= 10000 or code in (70, 71, 73, 74, 75, 76):
            return f"No pude verificar el cambio en el puerto USB de la webcam (código {code}).", "unverified"
        if needs_restart or code == 3010:
            return _CAMERA_RESTART
        return f"Windows no confirmó el cambio de la webcam (código {code}, estado PnP {problem}).", "unverified"
    return "Zero canceló el cambio de la webcam.", "stopped"


def _microphone(enabled):
    import pythoncom

    from core.wake_word import switch_listener_input

    pythoncom.CoInitialize()
    try:
        from pycaw.pycaw import AudioUtilities

        device = AudioUtilities.CreateDevice(AudioUtilities.GetMicrophone())
        if "steelseries sonar - microphone" not in device.FriendlyName.casefold():
            return "La entrada predeterminada ya no es el micrófono de SteelSeries Sonar.", "unverified"
        volume = device.EndpointVolume
        if not enabled:
            try:
                switch_listener_input(usb_pnp=True)
            except Exception as exc:
                return f"No cambié Sonar. Zero no pudo abrir USB PnP ({exc}).", "unverified"
        try:
            if bool(volume.GetMute()) == enabled:
                volume.SetMute(int(not enabled), None)
            if bool(volume.GetMute()) == enabled:
                return "Windows no confirmó el estado del micrófono.", "unverified"
        finally:
            if not volume.GetMute():
                switch_listener_input(usb_pnp=False)
        if enabled:
            return "SteelSeries Sonar activado. Zero volvió a su entrada habitual.", "verified"
        return "SteelSeries Sonar silenciado. Zero escucha por USB PnP.", "verified"
    finally:
        pythoncom.CoUninitialize()


def change_windows_device(device, enabled):
    if autonomy.stopped():
        return "Zero canceló el cambio del dispositivo.", "stopped"
    if device == "camera":
        with _CAMERA_LOCK:
            return _camera(enabled)
    if device == "microphone":
        with _MICROPHONE_LOCK:
            return _microphone(enabled)
    raise ValueError("Dispositivo no compatible")


def _audio_output(devices, name):
    """Empareja por nombre exacto y, si no, por contención única («LG FHD» → «LG FHD (NVIDIA…)»)."""
    def key(value):
        return " ".join(value.casefold().replace("(", " ").replace(")", " ").split())

    def contains(longer, shorter):
        words, wanted = longer.split(), shorter.split()
        if not wanted or len(wanted) > len(words):
            return False
        return any(words[index:index + len(wanted)] == wanted
                   for index in range(len(words) - len(wanted) + 1))

    wanted = key(name)
    exact = [device for device in devices if key(device.FriendlyName) == wanted]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    partial = [device for device in devices
               if contains(key(device.FriendlyName), wanted) or contains(wanted, key(device.FriendlyName))]
    return partial[0] if len(partial) == 1 else None


def _active_outputs(devices):
    names = sorted({device.FriendlyName for device in devices})
    shown = ", ".join(names[:3]) + ("…" if len(names) > 3 else "")
    return shown or "ninguna"


def change_audio_output(target):
    import pythoncom
    from comtypes import COMError
    from pycaw.pycaw import AudioUtilities, DEVICE_STATE, EDataFlow, ERole

    setting = _AUDIO_OUTPUTS[target]
    name = os.getenv(setting, "").strip()
    with _OUTPUT_LOCK:
        if autonomy.stopped():
            return "Zero canceló el cambio de la salida de audio.", "stopped"
        if not name:
            return f"Configura {setting} con el nombre de la salida de audio en Windows.", "unverified"
        pythoncom.CoInitialize()
        try:
            flow = EDataFlow.eRender.value
            devices = AudioUtilities.GetAllDevices(flow, DEVICE_STATE.ACTIVE.value)
            device = _audio_output(devices, name)
            if device is None:
                return f"No encontré «{name}». Salidas activas: {_active_outputs(devices)}.", "unverified"
            roles = (ERole.eConsole, ERole.eMultimedia)
            enumerator = AudioUtilities.GetDeviceEnumerator()
            previous = {role: enumerator.GetDefaultAudioEndpoint(flow, role.value).GetId() for role in roles}
            changed = [role for role in roles if previous[role] != device.id]

            def applied():
                return all(enumerator.GetDefaultAudioEndpoint(flow, role.value).GetId() == device.id
                           for role in roles)

            if changed:
                # Windows aplica el cambio con un pequeño retardo en algunos equipos.
                deadline = time.monotonic() + 1.5
                while not applied() and time.monotonic() < deadline:
                    try:
                        AudioUtilities.SetDefaultDevice(device.id, roles=list(changed))
                    except (OSError, COMError):
                        break
                    time.sleep(0.12)
                if applied():
                    return f"Salida de audio: {device.FriendlyName}.", "verified"
            if applied():
                return f"Salida de audio: {device.FriendlyName}.", "verified"
            for role in changed:
                try:
                    if enumerator.GetDefaultAudioEndpoint(flow, role.value).GetId() != previous[role]:
                        AudioUtilities.SetDefaultDevice(previous[role], roles=[role])
                except (OSError, COMError):
                    pass
            return f"Windows no confirmó el cambio a {device.FriendlyName}.", "unverified"
        finally:
            pythoncom.CoUninitialize()


def shutdown_windows():
    if autonomy.stopped():
        return "Zero canceló el apagado.", "stopped"
    executable = Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"
    result = subprocess.run(
        [str(executable), "/s", "/t", "0"],
        creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, check=False,
    )
    if result.returncode != 0:
        return f"Windows rechazó el apagado (código {result.returncode}).", "unverified"
    return "Windows recibió la orden de apagado.", "verified"
