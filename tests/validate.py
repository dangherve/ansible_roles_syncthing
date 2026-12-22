from pathlib import Path
import importlib.util
import xml.etree.ElementTree as ET
import yaml
from jinja2 import Environment, StrictUndefined
from jinja2.nativetypes import NativeEnvironment
root=Path(__file__).resolve().parents[1]
role=root/'roles/syncthing'
for p in root.rglob('*.yml'):
    yaml.safe_load(p.read_text())
config=yaml.safe_load((role/'tasks/validate.yml').read_text())
defaults=yaml.safe_load((role/'defaults/main.yml').read_text())
peers=next(t for t in config if t['name']=='Resolve folder peers')['vars']['folder_peers']
groups={'syncthing':['server1','server3','server2'],'storage_servers':['server1','server3'],'all':['server1','server3','server2']}
nenv=NativeEnvironment(undefined=StrictUndefined)
for entries, expected in [(['storage_servers','server2','server1'],['server1','server2','server3']),(['server3'],['server3']),(['syncthing'],['server1','server2','server3'])]:
    assert nenv.from_string(peers).render(folder_entries=entries,groups=groups)==expected
base=yaml.safe_load((root/'group_vars/syncthing.yml').read_text())['syncthing_folders'][0]
folder={**base,**base['host_overrides']['server2'],'peer_hosts':['server1','server3','server2']}
env=Environment(undefined=StrictUndefined)
env.filters['bool']=bool
ctx={**defaults,'syncthing_device_ids':{'server1':'CA','server3':'FR','server2':'FIXE'},'syncthing_config_version':37,'syncthing_local_folders':[folder],'syncthing_peer_hosts':['server1','server3'],'syncthing_local_device_id':'FIXE','inventory_hostname':'server2','syncthing_effective_api_key':'TEST-ONLY','hostvars':{'server1':{'syncthing_local_device_id':'CA','syncthing_peer_addresses':['dynamic','tcp://192.0.2.1:22000']},'server3':{'syncthing_local_device_id':'FR'},'server2':{'syncthing_local_device_id':'FIXE'}},'syncthing_device_overrides':{'server3':{'max_send_kbps':5120}}}
xml=ET.fromstring(env.from_string((role/'templates/config.xml.j2').read_text()).render(**ctx))
assert xml.find('folder/order').text=='newestFirst'
assert xml.find('folder/versioning/param').attrib['val']=='31536000'
assert xml.find("device[@name='server1']/address[2]").text=='tcp://192.0.2.1:22000'
assert xml.find("device[@name='server3']/maxSendKbps").text=='5120'
assert xml.find('folder/minDiskFree').text=='5'
assert xml.find('gui/password').text is None
# Check the comparator against the actual rendered template as well as synthetic fixtures.
spec = importlib.util.spec_from_file_location('compare_config', role/'files/compare_config.py')
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)
desired_xml = ET.tostring(xml)
ET.SubElement(xml.find('folder'), 'filesystemType').text = 'basic'
assert compare.equivalent(desired_xml, ET.tostring(xml))
xml.find('folder/maxConflicts').text = '42'
assert not compare.equivalent(desired_xml, ET.tostring(xml))
for p in (role/'templates').glob('*.j2'):
    # Parse Jinja syntax (Ansible-specific filters resolved only when rendered).
    env.parse(p.read_text())
print('PASS: YAML parsing, group/hostname resolution, template parsing and sample XML assertions')
