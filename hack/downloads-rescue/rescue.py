# Finds finished downloads on the old downloads image that no library holds,
# and copies them into the libraries (#5035).
#
#   rescue.py plan        prints a TSV plan to stdout: action, size, source, dest, note
#   rescue.py copy PLAN   copies every `copy` row of a reviewed plan
#
# Deluge moved a torrent into completed/ once it finished, so everything there
# counts as finished. A file in a library already is one whose size a library
# video has, since the arrs renamed what they imported.
import hashlib
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIBRARIES = Path('/libraries')
SOURCE = Path('/source/src')
# Each folder of finished downloads, and whether its rows start as `copy`.
ROOTS = {'completed': 'copy', 'old/completed': 'copy', 'old/Downloads': 'skip'}
VIDEO = {'.mkv', '.mp4', '.m4v', '.avi', '.mov', '.ts', '.wmv', '.mpg', '.mpeg', '.webm'}
SUBTITLE = {'.srt', '.ass', '.ssa', '.sub', '.idx', '.vtt', '.sup'}


def library_for(name):
	words = name.lower()
	uhd = re.search(r'2160p|\b4k\b|\buhd\b', words)
	# Fansub releases: a [Group] prefix, a bare episode number, or a batch.
	if re.match(r'\[[^\]]+\]', name) or re.search(r' - \d{2,4}\b|\(batch\)|\banime\b', words):
		return 'anime'
	if re.search(r'\bs\d{1,2}(e\d{1,3})?\b|\bseason\b', words):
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
	if lib == 'anime':
		show = re.match(r'(?:\[[^\]]*\]\s*)?(.+?)(?:\s+-\s+\d|\s*\[|\s+s\d|\s*\(|$)', name, re.I)
		if show and show[1].strip():
			return Path(lib, 'media', clean(show[1]), rel.name)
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
	rows = []
	for root, default in ROOTS.items():
		if not (SOURCE / root).is_dir():
			continue
		for entry in sorted((SOURCE / root).iterdir()):
			name = entry.name
			lib = library_for(name)
			files = [entry] if entry.is_file() else sorted(p for p in entry.rglob('*') if p.is_file())
			videos, subtitles = set(), []
			for src in files:
				ext = src.suffix.lower()
				if ext not in VIDEO and ext not in SUBTITLE:
					continue
				size = src.stat().st_size
				row = ['skip', size, str(src), str(destination(lib, name, src.relative_to(SOURCE / root))), root]
				if ext in SUBTITLE:
					subtitles.append(row)
				elif re.search(r'\bsample\b', str(src.relative_to(entry.parent)), re.I) and size < 500 << 20:
					row[4] = 'sample'
				elif size in sizes:
					row[4] = f'in library as {sizes[size]}'
				else:
					row[0] = default
					videos.add(Path(row[3]).parent)
				rows.append(row)
			# A subtitle goes along when a video beside it does.
			for row in subtitles:
				row[0] = 'copy' if Path(row[3]).parent in videos else 'skip'
				row[4] = 'subtitle'
	totals = {}
	for action, size, _, _, note in rows:
		why = 'in library' if note.startswith('in library') else note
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
