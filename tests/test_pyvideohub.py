import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "smartvideohub"
    / "pyvideohub.py"
)
SPEC = importlib.util.spec_from_file_location("pyvideohub", MODULE_PATH)
pyvideohub = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(pyvideohub)


class SmartVideoHubCallbackTest(unittest.TestCase):
    def test_callback_can_be_unsubscribed(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9990)
        updates = []

        unsubscribe = client.add_update_callback(
            lambda output_id: updates.append(output_id)
        )
        client._send_update_callback(output_id=14)
        unsubscribe()
        client._send_update_callback(output_id=15)

        self.assertEqual(updates, [14])

    def test_routing_update_notifies_the_changed_output(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9990)
        client.inputs[3] = "IPTV"
        client.initialised.set()
        updates = []
        client.add_update_callback(lambda output_id: updates.append(output_id))

        client.data_received(b"VIDEO OUTPUT ROUTING:\n13 2\n\n")

        self.assertEqual(client.outputs[14]["input"], 3)
        self.assertEqual(client.outputs[14]["input_name"], "IPTV")
        self.assertEqual(updates, [14])


class SmartVideoHubProtocolTest(unittest.TestCase):
    PRELUDE = (
        "PROTOCOL PREAMBLE:\nVersion: 1.2\n\n"
        "IDENTITY:\nModel: Blackmagic Streaming Encoder 4K\n"
        "Label: 编码器: CH0\nUnique ID: test-encoder\n\n"
        "NETWORK INTERFACE 0:\nName: Ethernet\n\n"
        "STREAM SETTINGS:\nCurrent Platform: Custom URL H.264\n"
        "Current URL: rtmp://example.invalid/live\n"
        "Available Custom Platforms: local\nStream Key: test-key\n\n"
        "STREAM STATE:\nStatus: Idle\nBitrate: 185899\n\n"
        "END PRELUDE:\n\n"
    ).encode("utf-8")

    def assert_encoder(self, client):
        self.assertTrue(client.initialised.is_set())
        self.assertEqual(client.model, pyvideohub.MODEL_STREAMING)
        self.assertEqual(client.name, "编码器: CH0")
        self.assertEqual(client.attrs["Unique ID"], "test-encoder")
        self.assertEqual(client.stream_set["Current Platform"], "Custom URL H.264")
        self.assertEqual(client.stream_set["Stream Key"], "test-key")
        self.assertEqual(client.stream_state["Status"], "Idle")

    def test_prelude_at_every_tcp_split(self):
        for position in range(len(self.PRELUDE) + 1):
            with self.subTest(position=position):
                client = pyvideohub.SmartVideoHub("127.0.0.1", 9977)
                client.data_received(self.PRELUDE[:position])
                client.data_received(self.PRELUDE[position:])
                self.assert_encoder(client)

    def test_crlf_prelude_one_byte_at_a_time(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9977)
        for byte in self.PRELUDE.replace(b"\n", b"\r\n"):
            client.data_received(bytes([byte]))
        self.assert_encoder(client)

    def test_numbered_unknown_block_does_not_pollute_settings(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9977)
        client.data_received(
            b"STREAM SETTINGS:\nVideo Mode: Auto\n"
            b"NETWORK INTERFACE 0:\nName: Ethernet\n\n"
        )
        self.assertEqual(client.stream_set, {"Video Mode": "Auto"})

    def test_setting_values_keep_colons_and_can_be_cleared(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9977)
        client.data_received(b"STREAM SETTINGS:\nStream Key: prefix: suffix\n\n")
        self.assertEqual(client.stream_set["Stream Key"], "prefix: suffix")
        client.data_received(b"STREAM SETTINGS:\nStream Key: \n\n")
        self.assertEqual(client.stream_set["Stream Key"], "")

    def test_live_updates_survive_fragmentation(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9977)
        client.data_received(self.PRELUDE)
        updates = []
        client.add_update_callback(lambda output_id: updates.append(output_id))
        for chunk in [b"STREAM ST", b"ATE:\nStat", b"us: Streaming\n\n"]:
            client.data_received(chunk)
        self.assertEqual(client.stream_state["Status"], "Streaming")
        self.assertEqual(updates, [0])

    def test_routing_updates_survive_fragmentation(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9990)
        client.inputs[3] = "IPTV"
        client.initialised.set()
        updates = []
        client.add_update_callback(lambda output_id: updates.append(output_id))
        for byte in b"VIDEO OUTPUT ROUTING:\n13 2\n\n":
            client.data_received(bytes([byte]))
        self.assertEqual(client.outputs[14]["input_name"], "IPTV")
        self.assertEqual(updates, [14])

    def test_web_presenter_still_recognized(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9977)
        client.data_received(self.PRELUDE.replace(
            b"Blackmagic Streaming Encoder 4K", b"Blackmagic Web Presenter HD"
        ))
        self.assert_encoder(client)

    def test_reconnect_discards_partial_line_and_block(self):
        client = pyvideohub.SmartVideoHub("127.0.0.1", 9977)
        client.data_received(b"STREAM SETTINGS:\nStream Key: incomplete")
        client.initialised.set()
        client.connection_made(None)
        self.assertFalse(client.initialised.is_set())
        client.data_received(self.PRELUDE)
        self.assert_encoder(client)


if __name__ == "__main__":
    unittest.main()
