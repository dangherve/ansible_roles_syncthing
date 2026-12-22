import importlib.util
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET

path = Path(__file__).resolve().parents[1] / 'roles/syncthing/files/compare_config.py'
spec = importlib.util.spec_from_file_location('compare_config', path)
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

DESIRED = '''<configuration version="37">
  <folder id="photos" path="/data/photos" type="sendreceive">
    <device id="A"><encryptionPassword /></device>
    <device id="B"><encryptionPassword /></device>
    <minDiskFree unit="%">5</minDiskFree>
    <maxConflicts>10</maxConflicts>
  </folder>
  <device id="A" name="a" compression="metadata"><address>dynamic</address></device>
  <device id="B" name="b" compression="metadata" introducer="false"><address>dynamic</address><address>tcp://example.invalid:22000</address></device>
  <gui enabled="true" tls="true"><address>127.0.0.1:8384</address><user/><password/><apikey>test</apikey></gui>
  <options><listenAddress>default</listenAddress><globalAnnounceServer>default</globalAnnounceServer><stunServer>default</stunServer></options>
</configuration>'''


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.actual = ET.fromstring(DESIRED)

    def check(self, expected=True, desired=DESIRED):
        self.assertEqual(config.equivalent(desired, ET.tostring(self.actual)), expected)

    def test_same(self):
        self.check()

    def test_native_defaults_formatting_and_order(self):
        folder = self.actual.find('folder')
        ET.SubElement(folder, 'filesystemType').text = 'basic'
        ET.SubElement(folder, 'versioning')
        folder.find('minDiskFree').text = '5.0'
        member = folder.find('device')
        member.set('introducedBy', '')
        folder.remove(member)
        folder.append(member)
        self.actual.find("device[@id='B']").attrib.pop('introducer')
        ET.SubElement(self.actual, 'defaults')
        ET.indent(self.actual)
        self.check()

    def test_deleted_folder(self):
        self.actual.append(ET.Element('folder', id='old'))
        self.check(False)

    def test_deleted_peer(self):
        self.actual.find('folder').append(ET.Element('device', id='C'))
        self.check(False)

    def test_deleted_remote_device(self):
        self.actual.append(ET.Element('device', id='C'))
        self.check(False)

    def test_changed_path(self):
        self.actual.find('folder').set('path', '/data/old')
        self.check(False)

    def test_changed_password(self):
        self.actual.find('gui/password').text = 'not-the-expected-hash'
        self.check(False)

    def test_removed_versioning(self):
        ET.SubElement(self.actual.find('folder'), 'versioning', type='simple')
        self.check(False)

    def test_removed_versioning_param(self):
        wanted = ET.fromstring(DESIRED)
        for tree in (wanted, self.actual):
            v = ET.SubElement(tree.find('folder'), 'versioning', type='simple')
            ET.SubElement(v, 'param', key='keep', val='10')
        ET.SubElement(self.actual.find('folder/versioning'), 'param', key='old', val='1')
        self.check(False, ET.tostring(wanted))

    def test_removed_address(self):
        ET.SubElement(self.actual.find("device[@id='B']"), 'address').text = 'tcp://old.invalid:22000'
        self.check(False)

    def test_reset_optional_max_conflicts(self):
        self.actual.find('folder/maxConflicts').text = '2'
        self.check(False)

    def test_unexpected_encryption(self):
        self.actual.find('folder/device/encryptionPassword').text = 'unexpected'
        self.check(False)

    def test_invalid_xml_refused(self):
        with self.assertRaises(ET.ParseError):
            config.equivalent(DESIRED, '<configuration>')

    def test_empty_desired_folder_list(self):
        wanted = ET.fromstring(DESIRED)
        wanted.remove(wanted.find('folder'))
        self.check(False, ET.tostring(wanted))

    def test_duplicate_members_refused(self):
        self.actual.find('folder').append(ET.Element('device', id='A'))
        with self.assertRaises(ValueError):
            self.check()


if __name__ == '__main__':
    unittest.main()
