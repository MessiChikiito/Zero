import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.windows_devices import _AUDIO_OUTPUTS, _audio_output, change_audio_output
from core.windows_media import MediaPlayback, PlaybackPeak, now_playing


class WindowsMediaTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Proveedor multimedia de Windows")
    def test_absent_session_and_metadata_without_cover(self):
        metadata = {
            "title": "Pista", "artist": "Artista", "album": "Álbum",
            "subtitle": "Pista", "source": "OperaSoftware.OperaGX", "playback": "Paused", "cover": None,
        }
        with patch("core.windows_media.subprocess.run") as run:
            run.return_value.stdout = "null"
            self.assertEqual(now_playing(), MediaPlayback("Multimedia", "Windows no tiene una sesión multimedia activa."))
            run.return_value.stdout = json.dumps(metadata)
            self.assertEqual(now_playing(), MediaPlayback("Pista", "Artista · Álbum · En pausa",
                                                         source=metadata["source"], playback="Paused",
                                                         artist="Artista", album="Álbum"))
            metadata.update(playback="Playing", position=12.5, duration=200)
            run.return_value.stdout = json.dumps(metadata)
            self.assertEqual(now_playing(), MediaPlayback("Pista", "Artista · Álbum",
                                                         source=metadata["source"], playback="Playing",
                                                         position=12.5, duration=200,
                                                         artist="Artista", album="Álbum"))

    @unittest.skipUnless(os.name == "nt", "Medidor de Windows")
    def test_paused_session_ignores_output_level(self):
        peak = PlaybackPeak("")
        peak._meter = SimpleNamespace(GetPeakValue=lambda: 0.8)
        self.assertEqual(peak.sample(), 0.0)
        peak._playing = True
        self.assertEqual(peak.sample(), 0.8)
        peak.close()
        self.assertEqual(peak.sample(), 0.0)

    def test_audio_output_requires_one_exact_match(self):
        name = "Audífonos de prueba"
        headphones = SimpleNamespace(FriendlyName=name)
        hands_free = SimpleNamespace(FriendlyName="Auriculares con micrófono (Hands-Free)")
        self.assertIs(_audio_output([hands_free, headphones], name), headphones)
        self.assertIsNone(_audio_output([hands_free], name))
        self.assertIsNone(_audio_output([headphones, SimpleNamespace(FriendlyName=name)], name))

    def test_audio_output_accepts_a_unique_short_or_prefix_name(self):
        tv = SimpleNamespace(FriendlyName="LG FHD (NVIDIA High Definition Audio)")
        speakers = SimpleNamespace(FriendlyName="Altavoces (Realtek(R) Audio)")
        headphones = SimpleNamespace(FriendlyName="Headphones (Realtek(R) Audio)")
        devices = [speakers, headphones, tv]
        # El nombre del .env puede quedarse corto cuando Windows renombra el endpoint.
        self.assertIs(_audio_output(devices, "LG FHD"), tv)
        self.assertIs(_audio_output(devices, "lg fhd"), tv)
        self.assertIs(_audio_output(devices, "Altavoces"), speakers)
        # «Realtek» aparece en dos salidas: mejor no cambiarla a ciegas.
        self.assertIsNone(_audio_output(devices, "Realtek"))

    def test_unknown_output_lists_the_active_devices(self):
        from core.windows_devices import _active_outputs

        outputs = [SimpleNamespace(FriendlyName="Uno"), SimpleNamespace(FriendlyName="Dos"),
                   SimpleNamespace(FriendlyName="Tres"), SimpleNamespace(FriendlyName="Cuatro")]
        self.assertEqual(_active_outputs(outputs), "Cuatro, Dos, Tres…")
        self.assertEqual(_active_outputs([]), "ninguna")

    @unittest.skipUnless(os.name == "nt", "Selector multimedia de Windows")
    def test_switch_preserves_communications_and_restores_a_partial_change(self):
        from pycaw.pycaw import AudioUtilities, ERole

        roles = (ERole.eConsole, ERole.eMultimedia, ERole.eCommunications)
        defaults = {role.value: "headphones" if role in roles[:2] else "chat" for role in roles}
        original = defaults.copy()
        monitor = SimpleNamespace(FriendlyName="Monitor de prueba", id="monitor")
        enumerator = SimpleNamespace(GetDefaultAudioEndpoint=lambda _, role: SimpleNamespace(
            GetId=lambda: defaults[role]))

        def set_default(endpoint, roles):
            defaults[roles[0].value] = endpoint
            if endpoint == monitor.id:
                raise OSError("Windows rechazó el segundo rol")

        with (
            patch.dict(os.environ, {_AUDIO_OUTPUTS["monitor"]: monitor.FriendlyName}),
            patch("core.windows_devices.autonomy.stopped", return_value=False),
            patch.object(AudioUtilities, "GetAllDevices", return_value=[monitor]),
            patch.object(AudioUtilities, "GetDeviceEnumerator", return_value=enumerator),
            patch.object(AudioUtilities, "SetDefaultDevice", side_effect=set_default) as set_device,
        ):
            self.assertEqual(change_audio_output("monitor")[1], "unverified")
        self.assertEqual(defaults, original)
        self.assertEqual(set_device.call_args_list[0].kwargs["roles"], list(roles[:2]))
