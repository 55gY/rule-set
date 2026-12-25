#!/usr/bin/env python3
"""Merge upstream rule sources into curated mihomo rule-provider files.

Outputs (under --out):
  meta/domain/{private,ai,direct-cn,proxy,geolocation-not-cn,fake-ip-filter}.list
  meta/ipcidr/{private,cn,proxy}.list
  meta/classical/asn-china.list
plus a .mrs twin for every domain/ipcidr file when --mihomo is given.

Priority model (first match wins in the client config):
  private > ai > direct-cn > proxy > geolocation-not-cn
Generation enforces it by subtraction:
  - ai entries are removed from every lower set;
  - direct-cn suffix entries covered by a proxy suffix are removed, but
    direct-cn exact entries under a proxy suffix are kept on purpose
    (China-reachable endpoints such as fonts.googleapis.com);
  - proxy entries covered by ai are removed;
  - geolocation entries covered by ai/proxy are removed.
Any upstream fetch failure aborts the whole build so previously published
outputs stay in place.
"""
import argparse
import ipaddress
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is required: pip install pyyaml")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOMAIN_TARGETS = ["private", "ai", "direct-cn", "proxy", "geolocation-not-cn", "fake-ip-filter"]
IP_TARGETS = ["private-ip", "cn-ip", "proxy-ip"]
# IP entries found inside a domain source go to the matching IP set.
SECONDARY_IP = {
    "private": "private-ip",
    "direct-cn": "cn-ip",
    "proxy": "proxy-ip",
    "geolocation-not-cn": "proxy-ip",
    "ai": "proxy-ip",
    "fake-ip-filter": "proxy-ip",
}
MIN_COUNTS = {
    "private": 20, "ai": 300, "direct-cn": 100000, "proxy": 15000,
    # geolocation is the residual after proxy subtraction, so it is small
    "geolocation-not-cn": 100, "fake-ip-filter": 100,
    "private-ip": 10, "cn-ip": 3000, "proxy-ip": 500, "asn-china": 4000,
}
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?\.)*[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?$")


class DomainSet:
    """exact / +.suffix / *.wildcard entries."""

    def __init__(self):
        self.exact = set()
        self.suffix = set()
        self.wild = set()

    def add(self, kind, domain):
        getattr(self, kind).add(domain)

    def __len__(self):
        return len(self.exact) + len(self.suffix) + len(self.wild)

    def counts(self):
        return len(self.exact), len(self.suffix), len(self.wild)

    @staticmethod
    def _parents(domain):
        parts = domain.split(".")
        return [".".join(parts[i:]) for i in range(1, len(parts))]

    def covers(self, domain):
        """True if this set matches `domain` itself."""
        if domain in self.exact or domain in self.suffix:
            return True
        parents = self._parents(domain)
        if any(p in self.suffix for p in parents):
            return True
        return bool(parents) and parents[0] in self.wild

    def covers_suffix(self, domain):
        """True if this set matches every host under `domain` (incl. apex)."""
        return domain in self.suffix or any(p in self.suffix for p in self._parents(domain))

    def prune(self):
        """Drop entries already covered by a suffix entry in the same set."""
        self.exact = {d for d in self.exact if not any(p in self.suffix for p in self._parents(d))}
        self.wild = {d for d in self.wild
                     if d not in self.suffix and not any(p in self.suffix for p in self._parents(d))}
        self.suffix = {d for d in self.suffix if not any(p in self.suffix for p in self._parents(d))}

    def subtract(self, other, keep_exact=False):
        """Remove entries covered by `other`. keep_exact preserves exact
        entries that only a suffix/wildcard in `other` would cover."""
        removed = 0
        new_exact = set()
        for d in self.exact:
            if d in other.exact or (not keep_exact and other.covers(d)):
                removed += 1
            else:
                new_exact.add(d)
        self.exact = new_exact
        new_suffix = {d for d in self.suffix if not other.covers_suffix(d)}
        removed += len(self.suffix) - len(new_suffix)
        self.suffix = new_suffix
        new_wild = {d for d in self.wild if not other.covers_suffix(d)}
        removed += len(self.wild) - len(new_wild)
        self.wild = new_wild
        return removed

    def apply_exclusions(self, exclusions):
        for entry in exclusions:
            kind, domain = parse_domain_entry(entry)
            if kind is None:
                continue
            if kind == "exact":
                self.exact.discard(domain)
            else:
                self.suffix = {d for d in self.suffix if d != domain and not d.endswith("." + domain)}
                self.exact = {d for d in self.exact if d != domain and not d.endswith("." + domain)}
                self.wild = {d for d in self.wild if d != domain and not d.endswith("." + domain)}

    def lines(self):
        def key(item):
            kind, d = item
            return (d.split(".")[::-1], kind)
        items = ([("exact", d) for d in self.exact]
                 + [("suffix", d) for d in self.suffix]
                 + [("wild", d) for d in self.wild])
        out = []
        for kind, d in sorted(items, key=key):
            out.append(d if kind == "exact" else ("+." + d if kind == "suffix" else "*." + d))
        return out


def normalize_domain(raw):
    d = raw.strip().strip("'\"").lower().rstrip(".")
    if not d or " " in d or "/" in d or ":" in d:
        return None
    if any(ord(c) > 127 for c in d):
        try:
            d = d.encode("idna").decode("ascii")
        except UnicodeError:
            return None
    if not DOMAIN_RE.match(d):
        return None
    try:
        ipaddress.ip_address(d)
        return None
    except ValueError:
        return d


def parse_domain_entry(entry):
    """mihomo domain-set entry -> (kind, domain) or (None, None)."""
    e = entry.strip().strip("'\"")
    if e.startswith("+."):
        kind, d = "suffix", e[2:]
    elif e.startswith("*."):
        kind, d = "wild", e[2:]
    elif e.startswith("."):
        kind, d = "suffix", e[1:]
    else:
        kind, d = "exact", e
    d = normalize_domain(d)
    return (kind, d) if d else (None, None)


TRANSIENT_HTTP = {408, 429, 500, 502, 503, 504}


def fetch(url, retries=5):
    """Fetch one upstream file.

    Transient failures (5xx/408/429, timeout, connection reset) retry with
    long exponential backoff so a brief raw.githubusercontent.com overload
    (e.g. 503 Backend.max_conn) does not kill the daily build.  Permanent
    HTTP errors such as 404 (upstream deleted the file) fail fast; either
    way the whole build aborts rather than publishing a partial result.
    """
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "55gY-rule-set-builder"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                if resp.status != 200:
                    raise urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, None)
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code not in TRANSIENT_HTTP:
                raise SystemExit(f"FETCH FAILED {url}: {exc}") from exc
            last = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last = exc
        if attempt + 1 < retries:
            delay = 5 * (2 ** attempt)  # 5, 10, 20, 40s
            print(f"fetch retry {attempt + 1}/{retries - 1} in {delay}s: {url} ({last})",
                  file=sys.stderr)
            time.sleep(delay)
    raise SystemExit(f"FETCH FAILED {url}: {last}")


def parse_source(text, domain_set, ip_set, asn_set, stats):
    """Parse any upstream format line by line into the given sets."""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if line == "payload:":
            continue
        if line.startswith("- "):
            line = line[2:].strip()
        # strip trailing comment outside quotes
        if " #" in line:
            line = line.split(" #", 1)[0].strip()
        line = line.strip(",").strip("'\"")
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("SERVER=/"):  # dnsmasq-china-list
            domain = line.split("/")[1] if line.count("/") >= 2 else ""
            d = normalize_domain(domain)
            if d:
                domain_set.add("suffix", d)
                stats["domain"] += 1
            else:
                stats["dropped"] += 1
            continue
        if "," in line:  # classical rule
            parts = [p.strip() for p in line.split(",")]
            rtype = parts[0].upper()
            value = parts[1] if len(parts) > 1 else ""
            if rtype == "DOMAIN":
                d = normalize_domain(value)
                if d:
                    domain_set.add("exact", d); stats["domain"] += 1
                else:
                    stats["dropped"] += 1
            elif rtype == "DOMAIN-SUFFIX":
                d = normalize_domain(value)
                if d:
                    domain_set.add("suffix", d); stats["domain"] += 1
                else:
                    stats["dropped"] += 1
            elif rtype == "DOMAIN-WILDCARD":
                kind, d = parse_domain_entry(value)
                if d and kind in ("wild", "suffix"):
                    domain_set.add(kind, d); stats["domain"] += 1
                else:
                    stats["dropped"] += 1
            elif rtype in ("IP-CIDR", "IP-CIDR6"):
                try:
                    ip_set.add(ipaddress.ip_network(value, strict=False))
                    stats["ip"] += 1
                except ValueError:
                    stats["dropped"] += 1
            elif rtype == "IP-ASN":
                if value.isdigit():
                    asn_set.add(int(value)); stats["asn"] += 1
                else:
                    stats["dropped"] += 1
            else:  # DOMAIN-KEYWORD/REGEX, PROCESS-*, USER-AGENT, ports...
                stats["dropped"] += 1
            continue
        # bare entry: domain-set syntax or bare CIDR
        try:
            net = ipaddress.ip_network(line, strict=False)
            if "/" in line:
                ip_set.add(net); stats["ip"] += 1
                continue
        except ValueError:
            pass
        kind, d = parse_domain_entry(line)
        if d:
            domain_set.add(kind, d); stats["domain"] += 1
        else:
            stats["dropped"] += 1


def collapse(networks):
    v4 = [n for n in networks if n.version == 4]
    v6 = [n for n in networks if n.version == 6]
    out = list(ipaddress.collapse_addresses(v4)) + list(ipaddress.collapse_addresses(v6))
    return sorted(out, key=lambda n: (n.version, int(n.network_address), n.prefixlen))


def write_list(path, header, lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(header)
        fh.write("\n".join(lines))
        fh.write("\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--mihomo", default=None, help="path to mihomo binary for .mrs conversion")
    ap.add_argument("--stats", default=None, help="write JSON stats to this path")
    args = ap.parse_args()

    with open(os.path.join(ROOT, "sources.yaml"), encoding="utf-8") as fh:
        sources = yaml.safe_load(fh)["sources"]
    with open(os.path.join(ROOT, "custom", "additions.yaml"), encoding="utf-8") as fh:
        additions = yaml.safe_load(fh) or {}
    with open(os.path.join(ROOT, "custom", "exclusions.yaml"), encoding="utf-8") as fh:
        exclusions = yaml.safe_load(fh) or {}

    domains = {t: DomainSet() for t in DOMAIN_TARGETS}
    ips = {t: set() for t in IP_TARGETS}
    asn = set()
    per_source = []

    for src in sources:
        for target, files in src["files"].items():
            for fname in files:
                url = src["base"] + fname
                text = fetch(url)
                stats = Counter()
                if target in domains:
                    parse_source(text, domains[target], ips[SECONDARY_IP[target]], set(), stats)
                elif target in ips:
                    parse_source(text, DomainSet(), ips[target], set(), stats)
                elif target == "asn-china":
                    parse_source(text, DomainSet(), set(), asn, stats)
                else:
                    raise SystemExit(f"unknown target {target}")
                per_source.append({"source": src["name"], "file": fname, "target": target,
                                   "bytes": len(text), **dict(stats)})
                print(f"{target:20s} {src['name']} {fname}: "
                      f"domain={stats['domain']} ip={stats['ip']} asn={stats['asn']} dropped={stats['dropped']}")

    # Exclusions first; additions are applied after priority subtraction.
    for target, entries in exclusions.items():
        domains[target].apply_exclusions(entries or [])

    # Priority subtraction.
    removed = {}
    for target in ("direct-cn", "proxy", "geolocation-not-cn"):
        removed[f"{target}-minus-ai"] = domains[target].subtract(domains["ai"])
    removed["direct-cn-suffix-minus-proxy"] = domains["direct-cn"].subtract(domains["proxy"], keep_exact=True)
    removed["geolocation-minus-proxy"] = domains["geolocation-not-cn"].subtract(domains["proxy"])
    removed["geolocation-minus-direct"] = domains["geolocation-not-cn"].subtract(domains["direct-cn"])
    # Hand additions are intentional exceptions: apply after subtraction so
    # exact endpoints survive under broader ai/proxy suffixes.
    for target, entries in additions.items():
        for entry in entries or []:
            kind, d = parse_domain_entry(entry)
            if d:
                domains[target].add(kind, d)
    for target in DOMAIN_TARGETS:
        domains[target].prune()

    ip_lines = {t: [str(n) for n in collapse(ips[t])] for t in IP_TARGETS}
    asn_lines = [f"IP-ASN,{n},no-resolve" for n in sorted(asn)]

    counts = {t: len(domains[t]) for t in DOMAIN_TARGETS}
    counts.update({t: len(ip_lines[t]) for t in IP_TARGETS})
    counts["asn-china"] = len(asn_lines)
    for target, minimum in MIN_COUNTS.items():
        if counts[target] < minimum:
            raise SystemExit(f"COUNT TOO LOW {target}: {counts[target]} < {minimum}, aborting publish")

    outputs = []
    for target in DOMAIN_TARGETS:
        path = os.path.join(args.out, "meta", "domain", f"{target}.list")
        e, s, w = domains[target].counts()
        header = (f"# 55gY/rule-set {target}: {counts[target]} entries "
                  f"(exact {e}, suffix {s}, wildcard {w})\n# sources: see README.md on main branch\n")
        write_list(path, header, domains[target].lines())
        outputs.append(("domain", path))
    ip_file = {"private-ip": "private", "cn-ip": "cn", "proxy-ip": "proxy"}
    for target in IP_TARGETS:
        path = os.path.join(args.out, "meta", "ipcidr", f"{ip_file[target]}.list")
        header = f"# 55gY/rule-set {target}: {counts[target]} entries\n# sources: see README.md on main branch\n"
        write_list(path, header, ip_lines[target])
        outputs.append(("ipcidr", path))
    asn_path = os.path.join(args.out, "meta", "classical", "asn-china.list")
    write_list(asn_path,
               f"# 55gY/rule-set asn-china: {counts['asn-china']} entries\n# sources: see README.md on main branch\n",
               asn_lines)

    if args.mihomo:
        for behavior, path in outputs:
            mrs = path[:-len(".list")] + ".mrs"
            subprocess.run([args.mihomo, "convert-ruleset", behavior, "text", path, mrs],
                           check=True, capture_output=True, text=True)
            print(f"mrs {mrs} {os.path.getsize(mrs)} bytes")

    summary = {"counts": counts, "removed": removed, "sources": per_source}
    print(json.dumps({"counts": counts, "removed": removed}, indent=2))
    if args.stats:
        with open(args.stats, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)


if __name__ == "__main__":
    main()
