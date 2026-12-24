# Finds finished media in the old downloads claims that no library holds, and
# copies it into the libraries (#5035).
#
#   rescue.py plan        prints a TSV plan to stdout: action, size, source, dest, note
#   rescue.py copy PLAN   copies every `copy` row of a reviewed plan
#
# A file counts as finished when the client that downloaded it holds every
# piece of it: Deluge's from its resume data, since it is scaled to 0, and
# qBittorrent's from its API. A file in a library already is one whose size a
# library file has, since the arrs renamed what they imported.
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIBRARIES = Path('/libraries')
DELUGE_CONFIG = Path('/deluge-config')
# Each client's /downloads, as this Job mounts it.
MOUNTS = {'deluge': Path('/deluge'), 'qbittorrent': Path('/qbittorrent')}
VIDEO = {'.mkv', '.mp4', '.m4v', '.avi', '.mov', '.ts', '.wmv', '.mpg', '.mpeg', '.webm'}
SUBTITLE = {'.srt', '.ass', '.ssa', '.sub', '.idx', '.vtt', '.sup'}


def bdecode(data, i=0):
	c = data[i:i + 1]
	if c == b'i':
		end = data.index(b'e', i)
		return int(data[i + 1:end]), end + 1
	if c in (b'l', b'd'):
		items, i = [], i + 1
		while data[i:i + 1] != b'e':
			item, i = bdecode(data, i)
			items.append(item)
		if c == b'l':
			return items, i + 1
		return {items[k].decode(errors='replace'): items[k + 1] for k in range(0, len(items), 2)}, i + 1
	colon = data.index(b':', i)
	end = colon + 1 + int(data[i:colon])
	return data[colon + 1:end], end


def text(value):
	return value.decode(errors='replace') if isinstance(value, bytes) else value


def deluge_torrents():
	labels = {}
	label_conf = DELUGE_CONFIG / 'label.conf'
	if label_conf.exists():
		# Deluge's config files are two JSON objects back to back: version, then data.
		raw = label_conf.read_text()
		_, end = json.JSONDecoder().raw_decode(raw)
		labels = json.JSONDecoder().raw_decode(raw[end:].lstrip())[0].get('torrent_labels', {})
	state = DELUGE_CONFIG / 'state'
	resume = bdecode((state / 'torrents.fastresume').read_bytes())[0]
	for infohash, blob in resume.items():
		data = bdecode(blob)[0]
		meta = state / f'{infohash}.torrent'
		info = bdecode(meta.read_bytes())[0]['info'] if meta.exists() else {}
		name = text(info.get('name', b'')) or infohash
		if 'pieces' not in data or 'piece length' not in info:
			yield 'deluge', name, labels.get(infohash, ''), None, None
			continue
		have = data['pieces']
		plen = info['piece length']
		files = info.get('files') or [{'length': info['length'], 'path': []}]
		mapped = [text(p) for p in data.get('mapped_files', [])]
		priority = data.get('file_priority', [])
		root = Path(text(data['save_path']))
		out, offset = [], 0
		for n, f in enumerate(files):
			length = f['length']
			first, last = offset // plen, (offset + length - 1) // plen
			offset += length
			if b'p' in f.get('attr', b'') or length == 0:
				continue
			rel = mapped[n] if n < len(mapped) and mapped[n] else str(Path(name, *map(text, f['path'])))
			wanted = n >= len(priority) or priority[n] > 0
			done = all(b & 1 for b in have[first:last + 1])
			out.append((Path(rel), length, wanted and done))
		yield 'deluge', name, labels.get(infohash, ''), root, out


def qbittorrent_torrents():
	base = os.environ.get('QBITTORRENT_URL', 'http://qbittorrent:8080')
	opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
	login = urllib.parse.urlencode({'username': os.environ.get('QBITTORRENT_USER', 'admin'), 'password': os.environ['QBITTORRENT_PASSWORD']})
	if opener.open(f'{base}/api/v2/auth/login', login.encode()).read() != b'Ok.':
		raise SystemExit('qBittorrent refused the login')

	def get(path):
		return json.load(opener.open(f'{base}/api/v2/{path}'))

	for t in get('torrents/info'):
		# Torrents saved under /data are the new ones, already in a library.
		if not t['save_path'].startswith('/downloads'):
			continue
		files = get(f'torrents/files?hash={t["hash"]}')
		yield 'qbittorrent', t['name'], t['category'], Path(t['save_path']), [(Path(f['name']), f['size'], f['priority'] > 0 and f['progress'] == 1) for f in files]


def library_for(name, hint):
	words = f'{hint} {name}'.lower()
	uhd = re.search(r'2160p|\b4k\b|\buhd\b', words)
	if 'anime' in words:
		return 'anime'
	if re.search(r'tv|sonarr', hint.lower()) or re.search(r'\bs\d{1,2}(e\d{1,3})?\b|\bseason\b', words):
		return 'tv4k' if uhd else 'tv'
	return 'movies4k' if uhd else 'movies'


def destination(lib, name, rel):
	"""Where Plex looks for a file, as best a release name tells."""
	clean = lambda s: re.sub(r'[._]+', ' ', s).strip(' -')
	if lib in ('tv', 'tv4k'):
		show = re.match(r'(.+?)[. _-]+(s\d{1,2}|season)', name, re.I)
		season = re.search(r'\bs(\d{1,2})(e\d|\b)', rel.name, re.I) or re.search(r'\bs(\d{1,2})', name, re.I)
		if show and season:
			return Path(lib, 'media', clean(show[1]), f'Season {int(season[1]):02d}', rel.name)
	if lib in ('movies', 'movies4k'):
		movie = re.match(r'(.+?)[. _(\[]+((?:19|20)\d\d)\b', name)
		if movie:
			return Path(lib, 'media', f'{clean(movie[1])} ({movie[2]})', rel.name)
	# Keep the torrent's own layout, in a folder named after it.
	return Path(lib, 'media', *(rel.parts if len(rel.parts) > 1 else (Path(name).stem, rel.name)))


def plan():
	sizes = {}
	for lib in sorted(p for p in LIBRARIES.iterdir() if (p / 'media').is_dir()):
		for dirpath, _, names in os.walk(lib / 'media'):
			for n in names:
				p = Path(dirpath, n)
				if p.suffix.lower() in VIDEO:
					sizes.setdefault(p.stat().st_size, str(p.relative_to(LIBRARIES)))
	rows, claimed = [], set()
	for client, name, hint, root, files in list(deluge_torrents()) + list(qbittorrent_torrents()):
		if files is None or not root.is_relative_to('/downloads'):
			why = 'no resume data, so its files are listed as orphans' if files is None else f'saved outside /downloads, in {root}'
			rows.append(['skip', 0, f'{client}:{name}', '', why])
			continue
		lib = library_for(name, hint)
		videos, subtitles = set(), []
		for rel, size, done in files:
			src = MOUNTS[client] / root.relative_to('/downloads') / rel
			claimed.add(src)
			ext = src.suffix.lower()
			if ext not in VIDEO and ext not in SUBTITLE:
				continue
			row = ['skip', size, str(src), str(destination(lib, name, rel)), f'{client} {hint or "unlabelled"}']
			if not done:
				row[4] = 'unfinished'
			elif not src.exists():
				row[4] = 'gone from the claim'
			elif ext in SUBTITLE:
				subtitles.append(row)
			elif re.search(r'\bsample\b', src.name, re.I) and size < 500 << 20:
				row[4] = 'sample'
			elif size in sizes:
				row[4] = f'in library as {sizes[size]}'
			else:
				row[0] = 'copy'
				videos.add(Path(row[3]).parent)
			rows.append(row)
		# A subtitle goes along when a video beside it does.
		for row in subtitles:
			row[0] = 'copy' if Path(row[3]).parent in videos else 'skip'
			row[4] = 'subtitle'
	for client, mount in MOUNTS.items():
		for dirpath, _, names in os.walk(mount):
			for n in names:
				p = Path(dirpath, n)
				if p.suffix.lower() in VIDEO and p not in claimed:
					size, rel = p.stat().st_size, p.relative_to(mount)
					note = f'in library as {sizes[size]}' if size in sizes else 'orphan: no client knows it, so it may be unfinished'
					rows.append(['skip', size, str(p), str(destination(library_for(rel.parts[0], ''), rel.parts[0], rel)), note])
	totals = {}
	for action, size, _, _, note in rows:
		why = 'in library' if note.startswith('in library') else 'to copy' if action == 'copy' else note
		count, total = totals.get((action, why), (0, 0))
		totals[(action, why)] = (count + 1, total + size)
	for (action, why), (count, total) in sorted(totals.items()):
		print(f'# {action:4} {count:6} files {total / 2**30:10.1f} GiB  {why}')
	print('# action\tsize\tsource\tdest\tnote')
	for row in rows:
		print('\t'.join(map(str, row)))


def sha256(path):
	h = hashlib.sha256()
	with open(path, 'rb') as f:
		while chunk := f.read(8 << 20):
			h.update(chunk)
	return h.hexdigest()


def copy_one(src, dest):
	src, dest = Path(src), LIBRARIES / dest
	if dest.exists():
		return 'exists' if dest.stat().st_size == src.stat().st_size else 'FAILED: a different file holds the destination'
	media = LIBRARIES / dest.relative_to(LIBRARIES).parts[0] / 'media'
	owner = media.stat()
	missing = [p for p in dest.parents if p != media and p.is_relative_to(media) and not p.exists()]
	dest.parent.mkdir(parents=True, exist_ok=True)
	# The Job runs as root; the apps writing here need the library's owner.
	for p in missing:
		os.chown(p, owner.st_uid, owner.st_gid)
	tmp = dest.with_name(dest.name + '.rescue-tmp')
	shutil.copyfile(src, tmp)
	if sha256(src) != sha256(tmp):
		tmp.unlink()
		return 'FAILED: checksums differ'
	os.chown(tmp, owner.st_uid, owner.st_gid)
	os.chmod(tmp, 0o644)
	os.replace(tmp, dest)
	return 'copied'


def copy(plan_path):
	rows = [line.rstrip('\n').split('\t') for line in open(plan_path) if line.strip() and not line.startswith('#')]
	todo = [(src, dest) for action, _, src, dest, *_ in rows if action == 'copy']
	failed = 0
	with ThreadPoolExecutor(int(os.environ.get('PARALLEL', '4'))) as pool:
		for (src, dest), result in zip(todo, pool.map(lambda r: copy_one(*r), todo)):
			print(f'{result}\t{src}\t{dest}', flush=True)
			failed += result.startswith('FAILED')
	print(f'{len(todo)} rows, {failed} failed')
	sys.exit(1 if failed else 0)


if __name__ == '__main__':
	plan() if sys.argv[1] == 'plan' else copy(sys.argv[2])
