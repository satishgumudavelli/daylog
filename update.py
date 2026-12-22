"""Self-update from GitHub releases. The only part of daylog that uses the network; it sends no data about you."""
import hashlib, json, os, subprocess, tempfile
from urllib.request import Request, urlopen

REPO = "satishgumudavelli/daylog"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
ver = lambda s: tuple(int(x) for x in s.lstrip("v").split("."))


def installed_version(here):
    """Version of the installed .deb, or None when running from a source copy (which must not update itself)."""
    if os.path.realpath(here) != "/usr/lib/daylog":
        return None
    r = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "daylog"], capture_output=True, text=True)
    return r.stdout.strip() or None


def newer(current, release):
    """-> (version, url, sha256) if the release has a .deb newer than current, else None."""
    version = release.get("tag_name", "").lstrip("v")
    if ver(version) <= ver(current):
        return None
    for a in release.get("assets", []):
        url, digest = a.get("browser_download_url", ""), a.get("digest") or ""
        if url.startswith(DOWNLOADS) and url.endswith(".deb") and digest.startswith("sha256:"):
            return version, url, digest[7:]
    return None


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "daylog"}), timeout=30) as r:
        return r.read()


def check(current):
    try:
        return newer(current, json.loads(fetch(API)))
    except (OSError, ValueError):  # offline, rate limited or an odd tag: try again next start
        return None


def install(url, sha256):
    """Download, verify the checksum, install with the system password dialog. -> error text, or "" on success."""
    try:
        data = fetch(url)
        if hashlib.sha256(data).hexdigest() != sha256:
            return "Download does not match the release checksum; nothing was installed."
        folder = tempfile.mkdtemp()
        os.chmod(folder, 0o755)  # apt reads the package as its own user
        deb = os.path.join(folder, "daylog.deb")
        with open(deb, "wb") as f:
            f.write(data)
        r = subprocess.run(["pkexec", "apt-get", "install", "-y", deb], capture_output=True, text=True)
        return "" if r.returncode == 0 else (r.stderr.strip()[-500:] or "Installation was cancelled.")
    except OSError as e:
        return str(e)
