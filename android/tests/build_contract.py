"""Portable checks for Android build/runtime metadata; no install, DB or family data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import re
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_paths import ANDROID, active_port

with TemporaryDirectory() as tmp:
    profile = Path(tmp)
    (profile / 'pgdata').mkdir()
    pid = profile / 'pgdata/postmaster.pid'
    pid.write_bytes(b'5\nignored\n7\n45432\n')
    assert active_port(profile) == 45432
    state = profile / 'runtime_state.json'
    state.write_text('{"pg_port":45432,"api_port":39888}', encoding='utf-8-sig')
    assert active_port(profile, 'api') == 39888 and active_port(profile) == 45432
    for port in ('45433', '0', '65536', 'abc', ''):
        pid.write_bytes(f'5\nignored\n7\n{port}\n'.encode())
        try:
            active_port(profile)
        except RuntimeError:
            continue
        raise AssertionError(port)

manifest = ET.parse(ANDROID / 'app/AndroidManifest.xml').getroot()
ns = '{http://schemas.android.com/apk/res/android}'
version, code = manifest.attrib[ns+'versionName'], manifest.attrib[ns+'versionCode']
assert manifest.attrib['package'] == 'cn.starplus.tutor' and int(code) > 7
assets = ANDROID / 'app/assets'
assert f'{version}（{code}）' in (assets / 'app.js').read_text('utf-8')
names = (ANDROID / 'assets.list').read_text('utf-8').splitlines()
assert sorted(names) == sorted(p.relative_to(assets).as_posix() for p in assets.rglob('*') if p.is_file())
fonts = set(re.findall(r'url\((fonts/[^)]+\.woff2)\)', (assets/'katex.min.css').read_text('utf-8')))
assert fonts and fonts.issubset(names)
print('Runtime ports, manifest, asset list OK', version, code, len(names))
for mode in sys.argv[1:]:
    assert mode in ('Clean', 'Family')
    with zipfile.ZipFile(ANDROID / 'release' / f'StarPlus-{mode}-{version}-code{code}.apk') as apk:
        assert not apk.testzip()
        assert ('family.bin' in apk.namelist()) == (mode == 'Family')
        assert [n for n in apk.namelist() if n.endswith('.dex')] == ['classes.dex']
        # On Windows namelist() normalizes backslashes, while Android requires exact ZIP paths.
        entries=[i.orig_filename for i in apk.infolist() if not i.is_dir()]
        assert all("\\" not in name for name in entries)
        assert len(entries)==len(set(entries))
        assert sorted(k[7:] for k in entries if k.startswith('assets/')) == sorted(names+['StarPlus.LICENSE'])
        assert apk.read('assets/StarPlus.LICENSE') == (ANDROID.parent/'LICENSE').read_bytes()
        assert all("assets/"+font in entries for font in fonts)
        for name in names:
            assert apk.read('assets/' + name) == (assets / name).read_bytes(), name
        print(mode, 'APK integrity, DEX, assets and snapshot boundary OK')
