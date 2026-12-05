#!/usr/bin/env python3
"""Offline shell regressions. All commands and router paths use synthetic fixtures."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
PROFILE = os.environ.get('MR1500X_PROFILE_DIR', str(Path(__file__).resolve().parents[1] / 'bridge'))


class Offline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='mr1500x-test-')
        self.root = Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'], FIXTURE=str(self.root))

    def tearDown(self):
        self.tmp.cleanup()

    def executable(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def shell(self, script, good=True):
        result = subprocess.run(['sh', '-c', script], env=self.env, text=True, capture_output=True)
        if good:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result

    def helper(self, name):
        return '. "%s/files/lib/functions/mr1500x-%s.sh"; ' % (REPO, name)

    def test_authentication_and_band_mapping(self):
        self.executable('wpa_cli', '#!/bin/sh\nprintf "bssid=00:00:00:00:00:00\\nwpa_state=%s\\n" "$STATE"\nexit "$CLI_EXIT"\n')
        for state, rc, expected in [('COMPLETED', 0, 0), ('4WAY_HANDSHAKE', 0, 1), ('ASSOCIATED', 0, 1), ('DISCONNECTED', 0, 1), ('COMPLETED', 1, 1)]:
            with self.subTest(state=state, rc=rc):
                self.env.update(STATE=state, CLI_EXIT=str(rc))
                result = self.shell(self.helper('wwan') + 'mr1500x_wwan_completed wlan0-vxd', False)
                self.assertEqual(result.returncode, expected)
        self.assertEqual(self.shell(self.helper('wwan') + 'mr1500x_wwan_radio wlan0-vxd; mr1500x_wwan_radio wlan1-vxd').stdout.split(), ['radio5g', 'radio2g'])
        self.assertNotEqual(self.shell(self.helper('wwan') + 'mr1500x_wwan_radio wlan9', False).returncode, 0)

    def test_performance_settings_upgrade_is_idempotent_and_profile_safe(self):
        root = self.root / 'router'
        (root / 'etc/config').mkdir(parents=True)
        (root / 'proc').mkdir()
        (root / 'proc/version').write_text('Linux version 4.4.176 (mr1500x@packet-recv-type) #3 Tue Dec 5\n')
        (root / 'proc/mounts').write_text('/dev/mtdblock4 /overlay jffs2 rw,noatime 0 0\n')
        profile = root / 'etc/config/network'
        profile.write_text('synthetic existing profile\n')
        env = dict(os.environ, ROOT=str(root))
        script = REPO / 'bridge/install-performance-settings.sh'
        for _ in range(2):
            result = subprocess.run(['sh', str(script)], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(profile.read_text(), 'synthetic existing profile\n')
        hook = root / 'etc/hotplug.d/iface/95-mr1500x-rx-mit'
        sysctl = root / 'etc/sysctl.d/95-mr1500x-backlog.conf'
        self.assertTrue(hook.is_file())
        self.assertIn('INTERFACE', hook.read_text())
        self.assertIn('net.core.netdev_max_backlog=2048', sysctl.read_text())
        for version, mounts in [
                ('Linux version 4.4.176 #3 Tue Dec 5\n', '/dev/mtdblock4 /overlay jffs2 rw,noatime 0 0\n'),
                ('Linux version 4.4.176 (mr1500x@packet-recv-type) #3 Tue Dec 5\n', '/dev/mtdblock4 /overlay jffs2 ro,noatime 0 0\n')]:
            (root / 'etc/hotplug.d/iface/95-mr1500x-rx-mit').unlink(missing_ok=True)
            (root / 'etc/sysctl.d/95-mr1500x-backlog.conf').unlink(missing_ok=True)
            (root / 'proc/version').write_text(version)
            (root / 'proc/mounts').write_text(mounts)
            result = subprocess.run(['sh', str(script)], env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((root / 'etc/hotplug.d/iface/95-mr1500x-rx-mit').exists())
            self.assertFalse((root / 'etc/sysctl.d/95-mr1500x-backlog.conf').exists())

    def test_lan_recovery(self):
        self.executable('uci', '#!/bin/sh\ncase "$3" in network.lan.proto) echo "$PROTO";; network.lan.ipaddr) echo "$ADDR";; network.lan.netmask) echo "$MASK";; esac\n')
        self.env.update(PROTO='static', MASK='255.255.255.0')
        for addr in ['198.51.100.40', '192.168.77.1']:
            self.env['ADDR'] = addr
            self.assertEqual(self.shell(self.helper('netup') + 'mr1500x_lan_settings').stdout.strip(), addr + ' 255.255.255.0')
        for proto in ['dhcp', 'none', '']:
            self.env['PROTO'] = proto
            self.assertNotEqual(self.shell(self.helper('netup') + 'mr1500x_lan_settings', False).returncode, 0)
        self.env['PROTO'] = 'static'
        for addr in ['', '192.168.1.256', '-1.2.3.4', '1.2.3', '1.2.3.4.5', '01.2.3.4', '1.2.3.4\n5.6.7.8', '1.2.3.4 garbage']:
            self.env['ADDR'] = addr
            self.assertNotEqual(self.shell(self.helper('netup') + 'mr1500x_lan_settings', False).returncode, 0, addr)
        self.env.update(ADDR='198.51.100.40', MASK='invalid')
        self.assertNotEqual(self.shell(self.helper('netup') + 'mr1500x_lan_settings', False).returncode, 0)
        self.executable('ip', '#!/bin/sh\necho "    inet 198.51.100.71/24 brd 198.51.100.255 scope global br-lan"\n')
        for addr, expected in [('198.51.100.1', 1), ('198.51.100.71', 0)]:
            self.assertEqual(self.shell(self.helper('netup') + 'mr1500x_has_lan_ip ' + addr, False).returncode, expected)

    def test_staged_profile_blocks_guard_beyond_grace(self):
        marker = self.root / 'profile-staged'
        marker.touch()
        helper = (REPO / 'files/lib/functions/mr1500x-netup.sh').read_text().replace('/var/run/mr1500x-profile-staged', str(marker))
        # A committed new IP must stay unapplied even after many watchdog ticks.
        result = self.shell(helper + '\nuci() { echo 192.168.77.1; }; for tick in 1 2 3 4 5 6 7 8 9; do if mr1500x_lan_settings; then exit 90; fi; done')
        self.assertEqual(result.stdout, '')

    def test_watch_handles_delayed_auth_and_netifd_retry(self):
        script = self.helper('wwan') + '''
phase=0
kill() { [ "$phase" -lt 11 ]; }
sleep() { phase=$((phase + 1)); }
logger() { :; }
mr1500x_wwan_completed() { [ "$phase" -ge 2 ] && [ "$phase" -ne 10 ]; }
mr1500x_wwan_ready() { [ "$phase" -ge 9 ] && [ "$phase" -le 10 ]; }
ubus() { echo "bus:$*"; [ "$phase" -ne 2 ]; }
ifup() { exit 99; }
ifdown() { exit 98; }
mr1500x_wwan_watch wlan0-vxd 12345
'''
        # Suppressed command output is captured via a separate synthetic log.
        script = script.replace('echo "bus:$*"', 'echo "bus:$*" >> "$FIXTURE/watch-log"').replace('echo "ifup:$phase"', 'echo "ifup:$phase" >> "$FIXTURE/watch-log"').replace('echo "ifdown:$phase"', 'echo "ifdown:$phase" >> "$FIXTURE/watch-log"')
        self.shell(script)
        log = (self.root / 'watch-log').read_text()
        self.assertEqual(log.count('add_device'), 7)
        self.assertEqual(log.count('network.interface.wwan up'), 6)
        self.assertEqual(log.count('network.interface.wwan down'), 1)
        self.assertNotIn('network reload', log)
        self.assertEqual(log.count('network.wireless down'), 1)

    def test_running_watch_freezes_for_staged_profile(self):
        marker = self.root / 'profile-staged'
        marker.touch()
        helper = (REPO / 'files/lib/functions/mr1500x-wwan.sh').read_text().replace('/var/run/mr1500x-profile-staged', str(marker))
        self.shell(helper + '''
phase=0
kill() { [ "$phase" -lt 10 ]; }
sleep() { phase=$((phase + 1)); }
mr1500x_wwan_completed() { return 0; }
mr1500x_wwan_ready() { return 1; }
ubus() { echo "unexpected mutation" >> "$FIXTURE/watch-log"; return 0; }
mr1500x_wwan_watch wlan0-vxd 12345
''')
        self.assertFalse((self.root / 'watch-log').exists())

    def test_vendor_country_domain(self):
        node = self.root / 'country'
        node.touch()
        for readback, expected in [(' ETSI ax ac', 0), ('FCC ax ac', 1), ('unspecified', 1), ('', 1)]:
            self.env['COUNTRY_READBACK'] = readback
            script = self.helper('wwan') + 'cat() { printf "%s\\n" "$COUNTRY_READBACK"; }; mr1500x_wwan_country wlan0-vxd IT "' + str(node) + '"'
            self.assertEqual(self.shell(script, False).returncode, expected)
            self.assertEqual(node.read_text(), 'IT\n')
        self.assertNotEqual(self.shell(self.helper('wwan') + 'mr1500x_wwan_country wlan0-vxd IT "%s/missing"' % self.root, False).returncode, 0)

    def test_station_mac_matches_stock_vxd_slot(self):
        for primary, expected in [('00:12:34:56:78:90', '32:12:34:56:78:90'), ('e0:12:34:56:78:90', '12:12:34:56:78:90')]:
            self.assertEqual(self.shell(self.helper('wwan') + 'mr1500x_wwan_station_mac ' + primary).stdout.strip(), expected)
        for bad in ['', '00:00:00:00:00:00', 'ff:ff:ff:ff:ff:ff', '01:12:34:56:78:90', 'invalid', '00:12:34:56:78:zz']:
            self.assertNotEqual(self.shell(self.helper('wwan') + 'mr1500x_wwan_station_mac "%s"' % bad, False).returncode, 0)

    def test_client_mac_provisioning_is_inactive_and_verified(self):
        net = self.root / 'net'
        for device, mac in [('wlan0','00:00:00:00:00:00'), ('wlan0-vxd','0e:00:00:00:00:00')]:
            (net/device).mkdir(parents=True)
            (net/device/'address').write_text(mac+'\n')
            (net/device/'flags').write_text('0x1002\n')
        helper=(REPO/'files/lib/functions/mr1500x-wwan.sh').read_text().replace('/sys/class/net',str(net))
        helper=helper.replace('[ -r /lib/functions/mr1500x-mac.sh ] || return 1','true').replace('. /lib/functions/mr1500x-mac.sh', ':')
        prelude='mr1500x_wifi_mac() { echo 00:12:34:56:78:90; }; '
        self.executable('ip', '#!/bin/sh\necho "$*" >> "$FIXTURE/ip-log"\n[ "$1 $2 $3 $5" = "link set dev address" ] || exit 99\n[ "$FAIL_IP" != "$4" ] || exit 1\n[ "$DROP_WRITE" != 1 ] || exit 0\nprintf "%s\\n" "$6" > "$FIXTURE/net/$4/address"\n')
        self.shell(helper+'\n'+prelude+'mr1500x_wwan_prepare_mac wlan0-vxd')
        self.assertEqual((net/'wlan0/address').read_text().strip(),'00:12:34:56:78:90')
        self.assertEqual((net/'wlan0-vxd/address').read_text().strip(),'32:12:34:56:78:90')
        log=(self.root/'ip-log').read_text()
        self.assertEqual(len(log.splitlines()),2)
        self.assertNotIn(' up',log)
        # Already correct live interfaces need no mutation.
        (net/'wlan0/flags').write_text('0x1003\n')
        (net/'wlan0-vxd/flags').write_text('0x1003\n')
        self.shell(helper+'\n'+prelude+'mr1500x_wwan_prepare_mac wlan0-vxd')
        self.assertEqual((self.root/'ip-log').read_text(),log)
        # A wrong MAC on an active interface is never changed.
        (net/'wlan0/address').write_text('00:00:00:00:00:00\n')
        self.assertNotEqual(self.shell(helper+'\n'+prelude+'mr1500x_wwan_prepare_mac wlan0-vxd',False).returncode,0)
        self.assertEqual((self.root/'ip-log').read_text(),log)
        (net/'wlan0/flags').write_text('0x1002\n')
        # A stale active VXD must prevent even the primary write.
        (net/'wlan0-vxd/address').write_text('0e:00:00:00:00:00\n')
        self.assertNotEqual(self.shell(helper+'\n'+prelude+'mr1500x_wwan_prepare_mac wlan0-vxd',False).returncode,0)
        self.assertEqual((self.root/'ip-log').read_text(),log)
        (net/'wlan0-vxd/flags').unlink()
        self.assertNotEqual(self.shell(helper+'\n'+prelude+'mr1500x_wwan_prepare_mac wlan0-vxd',False).returncode,0)
        self.assertEqual((self.root/'ip-log').read_text(),log)
        (net/'wlan0-vxd/flags').write_text('0x1002\n')
        for field in ['FAIL_IP','DROP_WRITE']:
            self.env[field]='wlan0' if field=='FAIL_IP' else '1'
            self.assertNotEqual(self.shell(helper+'\n'+prelude+'mr1500x_wwan_prepare_mac wlan0-vxd',False).returncode,0)
            self.env.pop(field)
        # The 2.4 GHz path is untouched by this correction.
        before=(self.root/'ip-log').read_text()
        self.shell(helper+'\n'+prelude+'mr1500x_wwan_prepare_mac wlan1-vxd')
        self.assertEqual((self.root/'ip-log').read_text(),before)

    def test_state_signatures_are_private_hashes(self):
        self.install_uci()
        (self.root / 'state').write_text(json.dumps({'mr1500x-wifi.wwan.device':'wlan0-vxd', 'mr1500x-wifi.wwan.key':'synthetic-private-key', 'mr1500x-wifi.radio5g.key':'synthetic-private-key', 'mr1500x-wifi.radio5g.country':'IT'}))
        run = self.root / 'run'
        run.mkdir()
        old = run / 'mr1500x-radio2g.sig'
        old.write_text('old synthetic private material')
        old.chmod(0o644)
        source = (REPO / 'files/etc/init.d/mr1500x-wifi').read_text().replace('. /lib/functions/mr1500x-mac.sh', ':').replace('/var/run/', str(run) + '/')
        result = self.shell(source + '\nsecure_runtime_files; wwan_sig; radio_sig radio5g; wwan_sig > "%s/mr1500x-wwan.sig"' % run)
        self.assertEqual(len(result.stdout.splitlines()), 2)
        for line in result.stdout.splitlines(): self.assertRegex(line, r'^[0-9a-f]{64}$')
        self.assertEqual(old.stat().st_mode & 0o777, 0o600)
        self.assertEqual((run / 'mr1500x-wwan.sig').stat().st_mode & 0o777, 0o600)

    def test_stop_uses_previous_active_band(self):
        script = (REPO / 'files/etc/init.d/mr1500x-wwan').read_text()
        script = script.replace('. /lib/functions/mr1500x-wwan.sh', '. "%s/files/lib/functions/mr1500x-wwan.sh"' % REPO)
        dev = self.root / 'active'
        dev.write_text('wlan0-vxd\n')
        self.executable('ubus', '#!/bin/sh\nprintf "%s\\n" "$*"\n')
        result = self.shell(script + '\nconfig_load() { :; }; config_get() { device=wlan1-vxd; }; ifdown() { :; };\nDEVF="%s"; PIDF="%s/pid"; CONF="%s/conf"; stop' % (dev, self.root, self.root))
        self.assertIn('remove_device {"name":"wlan0-vxd"}', result.stdout)
        self.assertFalse(dev.exists())

    def test_ui_band_publication_and_reload(self):
        self.install_uci()
        state = {'mr1500x-wifi.wwan.device': 'wlan0-vxd', 'wireless.wwan.ssid': 'synthetic', 'wireless.wwan.device': 'radio0'}
        (self.root / 'state').write_text(json.dumps(state))
        script = (REPO / 'files/etc/init.d/mr1500x-wifi').read_text().replace('. /lib/functions/mr1500x-mac.sh', ':')
        self.shell(script + '\npublish_wwan_to_wireless boot')
        state = json.loads((self.root / 'state').read_text())
        self.assertEqual(state['wireless.wwan.device'], 'radio1')
        self.assertEqual(state['wireless.wwan.ifname'], 'wlan0-vxd')
        for radio, dev in [('radio0', 'wlan1-vxd'), ('radio1', 'wlan0-vxd')]:
            state['wireless.wwan.device'] = radio
            (self.root / 'state').write_text(json.dumps(state))
            self.shell(script + '\npublish_wwan_to_wireless; sync_wwan_from_wireless')
            state = json.loads((self.root / 'state').read_text())
            for key in ['mr1500x-wifi.wwan.device', 'wireless.wwan.ifname', 'network.wwan.device']:
                self.assertEqual(state[key], dev)

    def test_firmware_credential_guards(self):
        builder = (REPO / 'build_image.sh').read_text()
        guards = []
        for label in ['no wireless passphrase anywhere', 'uplink ships off and credential-free']:
            match = re.search(r'chk "' + label + r'".*?<<"PY"\n(.*?)\nPY', builder, re.S)
            self.assertIsNotNone(match)
            guards.append(match.group(1))
        tree = self.root / 'firmware'
        (tree / 'etc/config').mkdir(parents=True)
        for name in ['wireless', 'mr1500x-wifi']:
            shutil.copyfile(REPO / 'files/etc/config' / name, tree / 'etc/config' / name)
        def guard(code):
            return subprocess.run(['python3', '-', str(tree)], input=code, text=True, capture_output=True)
        for code in guards:
            self.assertEqual(guard(code).returncode, 0)
        path = tree / 'etc/config/mr1500x-wifi'
        original = path.read_text()
        path.write_text(original.replace("option key ''", "option key 'synthetic-test-key'"))
        for code in guards:
            result = guard(code)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('synthetic-test-key', result.stderr)
        path.write_text(original.replace("option ssid ''", "option ssid 'synthetic-test-network'"))
        self.assertNotEqual(guard(guards[1]).returncode, 0)

    def install_uci(self):
        self.executable('uci', '''#!/usr/bin/env python3
import json, os, pathlib, sys
r=pathlib.Path(os.environ['FIXTURE']); p=r/'state'
s=json.loads(p.read_text()) if p.exists() else {}
a=[v for v in sys.argv[1:] if v != '-q']; cmd=a[0]; arg=a[1] if len(a)>1 else ''
with (r/'uci-log').open('a') as f: f.write(' '.join(a)+'\\n')
if os.environ.get('FAIL_UCI') == arg and not (r/'failed').exists():
    (r/'failed').touch(); sys.exit(1)
if cmd == 'get':
    if arg not in s: sys.exit(1)
    print(s[arg])
elif cmd in ('set','add_list'):
    key,value=arg.split('=',1); s[key]=value
elif cmd == 'changes':
    if os.environ.get('PENDING'): print('synthetic pending change')
elif cmd == 'batch':
    sys.stdin.read(); s['wireless.wwan.ssid']='synthetic'
elif cmd == 'commit':
    target=r/'etc/config'/arg
    if target.parent.exists(): target.write_text('synthetic committed config\\n')
elif cmd == 'revert':
    s={k:v for k,v in s.items() if not k.startswith(arg+'.')}
p.write_text(json.dumps(s))
''')

    def profile_fixture(self):
        if not PROFILE:
            self.skipTest('set MR1500X_PROFILE_DIR to generic profile script directory')
        self.install_uci()
        for name in ['id', 'uname']:
            self.executable(name, '#!/bin/sh\necho %s\n' % ('0' if name == 'id' else '4.4.176'))
        self.executable('opkg', '#!/bin/sh\nprintf "%s" "$IPKG_NO_SCRIPT" > "$FIXTURE/opkg-no-script"\nexit 0\n')
        for directory in ['etc/config', 'etc/init.d', 'root', 'var/run', 'sys/class/net/wlan0-vxd', 'sys/class/net/wlan1-vxd', 'sys/class/net/eth1.1', 'lib/functions', 'usr/sbin', 'profile']:
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        (self.root / 'etc/shadow').write_text('root:$6$synthetic-hash:0:0:99999:7:::\n')
        (self.root / 'etc/config/system').write_text('original system config\n')
        for f in ['lib/functions/mr1500x-wwan.sh', 'lib/functions/mr1500x-netup.sh', 'usr/sbin/wpa_cli', 'etc/init.d/mr1500x-wwan']:
            (self.root / f).touch()
        (self.root / 'lib/functions.sh').write_text('''config_load() { LOADED=$1; }
config_get() { case "$LOADED" in network) name=br-lan;; firewall) name=lan;; esac; }
config_foreach() { "$1" synthetic; }
''')
        for service in ['dnsmasq', 'odhcpd', 'relayd', 'mr1500x-wwan']:
            f = self.root / 'etc/init.d' / service
            f.write_text('''#!/bin/sh
name=${0##*/}
echo "$name $1" >> "$FIXTURE/services-log"
case "$1" in
 enabled) [ "$name" = dnsmasq ] ;;
 enable|disable)
 if [ "$FAIL_SERVICE" = "$name $1" ] && [ ! -e "$FIXTURE/failed" ]; then touch "$FIXTURE/failed"; exit 1; fi
 echo "$1" > "$FIXTURE/$name-state" ;;
 *) exit 99 ;;
esac
''')
            f.chmod(0o755)
        (self.root / 'lib/functions/mr1500x-netup.sh').write_text(self.helper('netup'))
        self.configs = ['network', 'dhcp', 'firewall', 'mr1500x-wifi', 'wireless', 'mr1500x-hw']
        for name in self.configs:
            (self.root / 'etc/config' / name).write_text('original ' + name + '\n')
        # Never read the actual private file: this fixture is invented.
        (self.root / 'profile/input').write_text('Lab network\n' + 'a' * 64 + '\nIT\n198.51.100.40\n255.255.255.0\n198.51.100.1\n')
        # Persistent-storage guards have independent fixture coverage.
        (self.root / 'profile/check-persistence.sh').write_text('# synthetic ready storage\nreturn 0\n')
        for name in ['apply-profile.sh', 'restore-profile.sh']:
            s = (Path(PROFILE) / name).read_text()
            for prefix in ['/etc/', '/lib/', '/usr/', '/sys/', '/root/', '/var/']:
                s = s.replace(prefix, str(self.root) + prefix)
            (self.root / 'profile' / name).write_text(s)

    def run_profile(self, band='5g', good=True):
        return self.shell('sh "%s/profile/apply-profile.sh" %s < "%s/profile/input"' % (self.root, band, self.root), good)

    def assert_restored(self, system='original system config\n'):
        for name in self.configs:
            self.assertEqual((self.root / 'etc/config' / name).read_text(), 'original ' + name + '\n')
        backups = list((self.root / 'root').glob('mercusys-before-profile-*'))
        self.assertEqual(len(backups), 1)
        for name in self.configs:
            self.assertEqual((backups[0] / 'config' / name).read_text(), 'original ' + name + '\n')
        log = (self.root / 'uci-log').read_text()
        for name in self.configs:
            self.assertIn('revert ' + name + '\n', log)
        self.assertEqual((self.root / 'dnsmasq-state').read_text().strip(), 'enable')
        self.assertEqual((self.root / 'relayd-state').read_text().strip(), 'disable')
        self.assertEqual((self.root / 'etc/config/system').read_text(), system)
        self.assertTrue((self.root / 'var/run/mr1500x-profile-staged').exists())
        for line in (self.root / 'services-log').read_text().splitlines():
            self.assertIn(line.split()[1], ['enabled', 'enable', 'disable'])

    def test_profile_5g_and_manual_restore(self):
        self.profile_fixture()
        self.run_profile()
        self.assertEqual((self.root / 'opkg-no-script').read_text(), '1')
        (self.root / 'etc/config/system').write_text('unrelated current system config\n')
        state = json.loads((self.root / 'state').read_text())
        expected = {'mr1500x-wifi.wwan.device':'wlan0-vxd', 'wireless.wwan.device':'radio1', 'network.lan.ipaddr':'192.168.77.1', 'network.wwan.ipaddr':'198.51.100.40', 'network.wwan.gateway':'198.51.100.1', 'network.stabridge.proto':'relay', 'network.stabridge.network':'lan wwan', 'network.stabridge.ipaddr':'198.51.100.40', 'dhcp.lan.ignore':'1', 'mr1500x-hw.hwnat.enabled':'0', 'firewall.synthetic.masq':'0', 'dhcp.wwan.ignore':'1', 'mr1500x-wifi.radio2g.enabled':'0', 'mr1500x-wifi.radio5g.enabled':'0', 'mr1500x-wifi.radio5g.country':'IT'}
        for key,value in expected.items(): self.assertEqual(state[key], value)
        log = (self.root / 'uci-log').read_text()
        for port in ['eth0.2', 'eth1.1']:
            self.assertIn('add_list network.synthetic.ports=' + port, log)
        backup = next((self.root / 'root').glob('mercusys-before-profile-*'))
        self.shell('sh "%s/restore-profile.sh"' % backup)
        self.assert_restored('unrelated current system config\n')

    def test_profile_2g(self):
        self.profile_fixture()
        self.run_profile('2g')
        state = json.loads((self.root / 'state').read_text())
        self.assertEqual(state['mr1500x-wifi.wwan.device'], 'wlan1-vxd')
        self.assertEqual(state['wireless.wwan.device'], 'radio0')

    def test_profile_failure_before_commit(self):
        self.profile_fixture()
        self.env['FAIL_UCI'] = 'network.stabridge.forward_dhcp=1'
        self.assertNotEqual(self.run_profile(good=False).returncode, 0)
        self.assert_restored()

    def test_profile_failure_after_commit(self):
        self.profile_fixture()
        self.env['FAIL_SERVICE'] = 'mr1500x-wwan enable'
        self.assertNotEqual(self.run_profile(good=False).returncode, 0)
        self.assert_restored()

    def test_profile_preserves_pending_changes(self):
        self.profile_fixture()
        self.env['PENDING'] = '1'
        self.assertNotEqual(self.run_profile(good=False).returncode, 0)
        self.assertEqual(list((self.root / 'root').iterdir()), [])

    def test_profile_requires_root_password(self):
        self.profile_fixture()
        for password in ['', '!', '*', '!locked']:
            (self.root / 'etc/shadow').write_text('root:' + password + ':0:0:99999:7:::\n')
            result = self.run_profile(good=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(list((self.root / 'root').iterdir()), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
