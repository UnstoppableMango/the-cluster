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
# Plex lists these as unmatched episodes when filed beside the real ones:
# extras folders, and anime's creditless openings, endings and promos.
EXTRAS = re.compile(r'(?i)featurettes?|extras?|deleted scenes|behind the scenes|interviews?|trailers?|bonus')
ANIME_EXTRAS = re.compile(r'(?i)\b(nc)?(op|ed)\s?\d*[a-z]?\b|\bpv\s?\d+|creditless|\bsp\b')
# Smaller videos are tracker promos and the like, not episodes.
MIN_VIDEO = 50 << 20
SUBTITLE = {'.srt', '.ass', '.ssa', '.sub', '.idx', '.vtt', '.sup'}


def library_for(name, file):
	# \b treats _ as a letter, and some releases use it for spaces.
	words = f'{name} {file}'.lower().replace('_', ' ')
	uhd = re.search(r'2160p|\b4k\b|\buhd\b', words)
	# Fansub releases: a [Group] prefix, a bare episode number, or a batch.
	if any(re.match(r'\[[^\]]+\]', n) for n in (name, file)) or re.search(r' - \d{2,4}\b|\(batch\)|\banime\b', words):
		return 'anime'
	if re.search(r'\bs\d{1,2}(e\d{1,3})?\b|\bseason\b', words):
		return 'tv4k' if uhd else 'tv'
	return 'movies4k' if uhd else 'movies'


# Each library's existing title folders by key, so a show joins its folder.
# Only a movie's key keeps the year, which a remake differs by.
FOLDERS = {}


def key(lib, title):
	title = title.lower()
	if not lib.startswith('movies'):
		title = re.sub(r'\((19|20)\d\d\)', '', title)
	# \W keeps letters of any script, so 呪術廻戦 keys apart from 進撃の巨人.
	return re.sub(r'[\W_]', '', title)


def folder(lib, title):
	"""The library's folder for a title, else the first spelling this plan used."""
	return FOLDERS.setdefault((lib, key(lib, title)), title)


def destination(lib, name, rel):
	"""Where Plex looks for a file, as best the file or release name tells."""
	clean = lambda s: re.sub(r'[._\s]+', ' ', s).strip(' -')
	# A batch folder often names a range or a typo; the file usually names the show.
	for title in (rel.stem, name) if lib in ('tv', 'tv4k', 'anime') else (name, rel.stem):
		if lib in ('tv', 'tv4k'):
			show = re.match(r'(.+?)[. _-]+(s\d{1,2}|season)', title, re.I)
			season = re.search(r'\bs(\d{1,2})(e\d|\b)', rel.name.replace('_', ' '), re.I) or re.search(r'\bs(\d{1,2})', title.replace('_', ' '), re.I)
			if show and season:
				return Path(lib, 'media', folder(lib, clean(show[1])), f'Season {int(season[1]):02d}', rel.name)
		if lib in ('movies', 'movies4k'):
			movie = re.match(r'(.+?)[. _(\[]+((?:19|20)\d\d)\b', title)
			if movie:
				return Path(lib, 'media', folder(lib, f'{clean(movie[1])} ({movie[2]})'), rel.name)
		if lib == 'anime':
			show = re.match(r'(?:\[[^\]]*\]\s*)?(.+?)(?:\s+-\s+\d|\s*\[|\s+s\d|\s*\(|$)', title, re.I)
			# Some releases number episodes with no dash before the number.
			title = re.sub(r'\s+\d{1,4}$', '', clean(show[1])) if show else ''
			if title and not title.isdigit():
				return Path(lib, 'media', folder(lib, title), rel.name)
	# Keep the torrent's own layout, in a folder named after it.
	return Path(lib, 'media', *(rel.parts if len(rel.parts) > 1 else (Path(name).stem, rel.name)))


def raise_error(e):
	raise e


def walk(root):
	# Path.rglob and a bare os.walk skip unreadable directories, leaving files out of the plan unseen.
	for dirpath, _, names in os.walk(root, onerror=raise_error):
		yield from (Path(dirpath, n) for n in names)


def plan():
	sizes = {}
	for lib in sorted(p for p in LIBRARIES.iterdir() if (p / 'media').is_dir()):
		for title in (lib / 'media').iterdir():
			FOLDERS.setdefault((lib.name, key(lib.name, title.name)), title.name)
		for p in walk(lib / 'media'):
			if p.suffix.lower() in VIDEO:
				sizes.setdefault(p.stat().st_size, str(p.relative_to(LIBRARIES)))
	rows = []
	for root, default in ROOTS.items():
		if not (SOURCE / root).is_dir():
			continue
		for entry in sorted((SOURCE / root).iterdir()):
			name = entry.name
			files = [entry] if entry.is_file() else sorted(p for p in walk(entry) if p.is_file())
			start, subtitles = len(rows), []
			for src in files:
				ext = src.suffix.lower()
				if ext not in VIDEO and ext not in SUBTITLE:
					continue
				size = src.stat().st_size
				rel = src.relative_to(SOURCE / root)
				lib = library_for(name, src.stem)
				row = ['skip', size, str(src), str(destination(lib, name, rel)), root]
				if ext in SUBTITLE:
					subtitles.append(row)
				elif re.search(r'\bsample\b', str(src.relative_to(entry.parent)), re.I) and size < 500 << 20:
					row[4] = 'sample'
				elif size < MIN_VIDEO:
					row[4] = 'too small to be an episode'
				elif any(EXTRAS.fullmatch(part) for part in rel.parts[:-1]) or lib == 'anime' and ANIME_EXTRAS.search(src.stem):
					row[4] = 'extra'
				elif size in sizes:
					row[4] = f'in library as {sizes[size]}'
				else:
					row[0] = default
				rows.append(row)
			# A movie folder holds one movie; smaller videos beside it are extras.
			movies = {}
			for row in rows[start:]:
				# Multipart releases need every part.
				if row[0] == 'copy' and row[3].startswith('movies') and not re.search(r'(?i)\b(cd|disc|disk|part|pt)\s?\d', Path(row[2]).stem):
					movies.setdefault(Path(row[3]).parent, []).append(row)
			for group in movies.values():
				for row in sorted(group, key=lambda r: r[1])[:-1]:
					row[0], row[4] = 'skip', 'smaller video beside the movie'
			videos = {Path(row[3]).parent for row in rows[start:] if row[0] == 'copy'}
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
	try:
		return copy_file(Path(src), LIBRARIES / dest)
	except OSError as e:
		return f'FAILED: {e}'


def copy_file(src, dest):
	if dest.exists():
		same = dest.stat().st_size == src.stat().st_size and sha256(dest) == sha256(src)
		return 'exists' if same else 'FAILED: a different file holds the destination'
	media = LIBRARIES / dest.relative_to(LIBRARIES).parts[0] / 'media'
	owner = media.stat()
	missing = [p for p in dest.parents if p != media and p.is_relative_to(media) and not p.exists()]
	dest.parent.mkdir(parents=True, exist_ok=True)
	# The Job runs as root; the apps writing here need the library's owner.
	for p in missing:
		os.chown(p, owner.st_uid, owner.st_gid)
	tmp = dest.with_name(dest.name + '.rescue-tmp')
	try:
		shutil.copyfile(src, tmp)
		if sha256(src) != sha256(tmp):
			return 'FAILED: checksums differ'
		os.chown(tmp, owner.st_uid, owner.st_gid)
		os.chmod(tmp, 0o644)
		# A link, unlike a rename, fails rather than replace a file another writer put there meanwhile.
		os.link(tmp, dest)
	finally:
		tmp.unlink(missing_ok=True)
	return 'copied'


def copy(plan_path):
	rows = [line.rstrip('\n').split('\t') for line in open(plan_path) if line.strip() and not line.startswith('#')]
	todo = [(src, dest) for action, _, src, dest, *_ in rows if action == 'copy']
	# Two rows writing one file would race on its temp name; the plan must pick one.
	dests = [dest for _, dest in todo]
	if dupes := sorted({d for d in dests if dests.count(d) > 1}):
		raise SystemExit('several copy rows share a dest:\n' + '\n'.join(dupes))
	failed = 0
	with ThreadPoolExecutor(int(os.environ.get('PARALLEL', '4'))) as pool:
		for (src, dest), result in zip(todo, pool.map(lambda r: copy_one(*r), todo)):
			print(f'{result}\t{src}\t{dest}', flush=True)
			failed += result.startswith('FAILED')
	print(f'{len(todo)} rows, {failed} failed')
	sys.exit(1 if failed else 0)


if __name__ == '__main__':
	plan() if sys.argv[1] == 'plan' else copy(sys.argv[2])
