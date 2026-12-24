# Seeds qBittorrent's config before it starts. The WebUI password and the
# localhost bypass are set on every start; the categories and seeding limits
# only when absent, so edits made in the UI survive.
import base64
import hashlib
import json
import os
import secrets
from pathlib import Path

LIBRARIES = ['tv', 'tv4k', 'movies', 'movies4k', 'anime']
UID = GID = 1000

config_dir = Path('/config/qBittorrent')
config_dir.mkdir(parents=True, exist_ok=True)
conf_path = config_dir / 'qBittorrent.conf'
lines = conf_path.read_text().splitlines() if conf_path.exists() else []


def set_key(section, key, value, overwrite=True):
	header = f'[{section}]'
	if header not in lines:
		lines.extend([header, ''])
	start = lines.index(header) + 1
	for i in range(start, len(lines)):
		if lines[i].startswith('['):
			break
		if lines[i].split('=', 1)[0] == key:
			if overwrite:
				lines[i] = f'{key}={value}'
			return
	lines.insert(start, f'{key}={value}')


def write(path, text):
	# Replace rather than truncate, so a full claim leaves the old file whole.
	tmp = path.with_suffix(path.suffix + '.tmp')
	tmp.write_text(text)
	os.replace(tmp, path)


# https://github.com/qbittorrent/qBittorrent/blob/master/src/base/utils/password.cpp
salt = secrets.token_bytes(16)
key = hashlib.pbkdf2_hmac('sha512', os.environ['WEBUI_PASSWORD'].encode(), salt, 100000, dklen=64)
set_key('Preferences', 'WebUI\\Password_PBKDF2',
		'"@ByteArray(' + base64.b64encode(salt).decode() + ':' + base64.b64encode(key).decode() + ')"')
# gluetun's port forwarding command sets the listening port over the API on
# localhost, which only the containers in this pod reach.
set_key('Preferences', 'WebUI\\LocalHostAuth', 'false')

# Seed to ratio 1.0 or 14 days, then stop. Stop rather than remove, so
# torrents already past the limits survive; the arrs remove what they grabbed.
set_key('BitTorrent', 'Session\\GlobalMaxRatio', '1', overwrite=False)
set_key('BitTorrent', 'Session\\GlobalMaxSeedingMinutes', '20160', overwrite=False)
set_key('BitTorrent', 'Session\\ShareLimitAction', 'Stop', overwrite=False)
write(conf_path, '\n'.join(lines) + '\n')

categories_path = config_dir / 'categories.json'
categories = json.loads(categories_path.read_text()) if categories_path.exists() else {}
for lib in LIBRARIES:
	categories.setdefault(lib, {'save_path': f'/data/{lib}/torrents', 'download_path': False})
write(categories_path, json.dumps(categories, indent=4) + '\n')

torrents = [Path(f'/data/{lib}/torrents') for lib in LIBRARIES]
for path in torrents:
	path.mkdir(exist_ok=True)
# Not recursive: only qBittorrent writes under torrents/, and the libraries
# are tens of TiB.
for path in [config_dir, conf_path, categories_path] + torrents:
	os.chown(path, UID, GID)
print('qBittorrent config seeded')
