# Checks each gluetun listed in $TUNNELS and pushes one result per tunnel to
# the Gatus external endpoint vpn_<app>.
#
# A leak is pushed as a failure, which pages at once. A tunnel that is down is
# not pushed at all, so its 15-minute heartbeat in Gatus pages after three
# missed runs. Gatus fails an external endpoint on one bad push, which would
# page on every gluetun restart.
import json
import os
import ssl
import sys
import urllib.parse
import urllib.request


def verdict(tunnel, home_ip, public, port):
	"""Judges one tunnel. The reason reaches ntfy, so it names no address."""
	ip = (public or {}).get("public_ip")
	if not ip:
		return "down", "no exit IP"
	if ip == home_ip:
		return "leak", "exit IP is the home IP"
	if public.get("country") != tunnel["country"]:
		return "down", f"exits in {public.get('country') or 'an unknown country'}"
	if tunnel.get("portForward") and not port.get("port"):
		return "down", "no forwarded port"
	return "ok", ""


def get(url, headers=None):
	with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=10) as r:
		return r.read().decode()


def check(tunnel, home_ip):
	key = {"X-API-Key": os.environ["GLUETUN_APIKEY"]}
	try:
		public = json.loads(get(f"{tunnel['url']}/v1/publicip/ip", key))
		port = None
		if tunnel.get("portForward"):
			port = json.loads(get(f"{tunnel['url']}/v1/portforward", key))
	except (OSError, ValueError) as e:
		return "down", f"control server: {e}"
	return verdict(tunnel, home_ip, public, port)


def push(app, success, error):
	# Pins Gatus' self-signed cert, which carries no name to check.
	ctx = ssl.create_default_context(cafile="/secrets/cert")
	ctx.check_hostname = False
	ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
	with open("/secrets/token") as f:
		token = f.read().strip()
	query = urllib.parse.urlencode({"success": str(success).lower(), "error": error})
	url = f"{os.environ['GATUS_URL']}/api/v1/endpoints/vpn_{app}/external?{query}"
	req = urllib.request.Request(url, method="POST", headers={"Authorization": f"Bearer {token}"})
	urllib.request.urlopen(req, context=ctx, timeout=30).close()


def main():
	with open(os.environ["TUNNELS"]) as f:
		tunnels = json.load(f)
	home_ip = get("https://ipinfo.io/ip").strip()
	if not home_ip:
		sys.exit("no home IP, so a leak cannot be told apart")
	failed = False
	for tunnel in tunnels:
		status, reason = check(tunnel, home_ip)
		print(tunnel["app"], status, reason, flush=True)
		if status == "down":
			continue
		try:
			push(tunnel["app"], status == "ok", reason)
		except OSError as e:
			print(tunnel["app"], "push failed:", e, file=sys.stderr)
			failed = True
	sys.exit(failed)


if __name__ == "__main__":
	main()
