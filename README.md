# speedtest-cli

> Command-line bandwidth tester using [speedtest.net](https://www.speedtest.net) — Python 3.11+ port with IPv6 support and high-speed tuning.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-Apache%202.0-4CAF50?style=for-the-badge)
![Platform](https://img.shields.io/badge/Platform-FreeBSD%20%7C%20Linux-555555?style=for-the-badge&logo=linux&logoColor=white)
![Dependencies](https://img.shields.io/badge/Dependencies-None-brightgreen?style=for-the-badge)
![IPv6](https://img.shields.io/badge/IPv6-Supported-blueviolet?style=for-the-badge)

A Python 3.11+ port of Matt Martz's original
[speedtest-cli](https://github.com/sivel/speedtest-cli) (v0.3.4).
All Python 2 compatibility shims have been removed. Adds native IPv6 support
and throughput tuning for fast symmetric links.

## How it works

speedtest-cli measures your internet connection speed by talking directly to
the [speedtest.net](https://www.speedtest.net) infrastructure:

1. **Configuration** — fetches your ISP and location from the speedtest.net
   API to identify geographically close test servers.
2. **Server selection** — probes the 5 nearest servers with latency pings and
   picks the lowest-latency one.
3. **Download** — opens N concurrent HTTP threads (default: 16, controlled by
   `--threads`), each downloading a large random image from the test server
   for up to 10 seconds. Throughput is calculated from total bytes received
   divided by elapsed time.
4. **Upload** — opens N concurrent HTTP threads, each POSTing a payload of
   4 MB or 8 MB to the test server for up to 10 seconds. Throughput is
   calculated from total bytes sent divided by elapsed time.

No browser, no Flash, no Electron — just Python and the stdlib.

---

## Quick start

```sh
# IPv4
speedtest-cli

# IPv6
speedtest-cli --ipv6

# Scripting-friendly one-liner
speedtest-cli --simple
```

```
Retrieving speedtest.net configuration...
Retrieving speedtest.net server list...
Testing from Example ISP (203.0.113.1)...
Selecting best server based on latency...
Hosted by SomeHost (City) [12.34 km]: 5.123 ms
Testing download speed........................................
Download: 445.48 Mbit/s
Testing upload speed....................
Upload: 441.30 Mbit/s
```

---

## Requirements

- Python 3.11 or later
- No third-party dependencies — stdlib only

---

## Installation

```sh
cp speedtest-cli.py /usr/local/bin/speedtest-cli
chmod +x /usr/local/bin/speedtest-cli
```

---

## Options

| Option | Description |
|---|---|
| `--ipv6` | Run the entire test over IPv6 via `ipv6.speedtest.net` |
| `--simple` | Suppress verbose output; show only ping, download, and upload |
| `--bytes` | Display results in bytes/s instead of bits/s |
| `--secure` | Use HTTPS for all speedtest.net connections |
| `--share` | Generate a speedtest.net shareable result image URL |
| `--list` | List nearby speedtest.net servers sorted by distance |
| `--server ID` | Test against a specific server ID (use `--list` to find IDs) |
| `--source IP` | Bind to a specific source IPv4 address |
| `--mini URL` | Test against a [Speedtest Mini](https://www.speedtest.net/mini) server |
| `--threads N` | Number of concurrent threads for download/upload (default: 16, max: 32) |
| `--timeout N` | HTTP timeout in seconds (default: 10) |
| `--version` | Print version and exit |

---

## Examples

<details>
<summary><strong>Standard IPv4 test</strong></summary>

```sh
speedtest-cli
```

```
Retrieving speedtest.net configuration...
Retrieving speedtest.net server list...
Testing from Example ISP (203.0.113.1)...
Selecting best server based on latency...
Hosted by SomeHost (City) [12.34 km]: 5.123 ms
Testing download speed........................................
Download: 445.48 Mbit/s
Testing upload speed....................
Upload: 441.30 Mbit/s
```

</details>

<details>
<summary><strong>IPv6 test</strong></summary>

```sh
speedtest-cli --ipv6
```

The origin IP in the output will be your IPv6 address:

```
Testing from Example ISP (2001:db8:1234::1)...
```

</details>

<details>
<summary><strong>Simple output — for scripting and cron jobs</strong></summary>

```sh
speedtest-cli --simple
```

```
Ping: 5.123 ms
Download: 445.48 Mbit/s
Upload: 441.30 Mbit/s
```

In bytes per second:

```sh
speedtest-cli --simple --bytes
```

```
Ping: 5.123 ms
Download: 55.69 MByte/s
Upload: 55.16 MByte/s
```

</details>

<details>
<summary><strong>Select a specific server</strong></summary>

```sh
# List servers sorted by distance
speedtest-cli --list

# Test against a specific server ID
speedtest-cli --server 1234
```

</details>

<details>
<summary><strong>Other combinations</strong></summary>

Force HTTPS and bind to a specific source address:

```sh
speedtest-cli --secure --source 192.168.1.10
```

IPv6 over HTTPS:

```sh
speedtest-cli --ipv6 --secure
```

Tune thread count for the link speed:

```sh
# Slow or congested link
speedtest-cli --threads 4

# Gigabit (default)
speedtest-cli --threads 16

# Multi-gigabit
speedtest-cli --threads 32
```

</details>

---

## IPv6 support

### Why test over IPv6?

Running both `speedtest-cli` (IPv4) and `speedtest-cli --ipv6` and comparing
the results is a useful diagnostic, not just a novelty. There are three
practical reasons to do this:

**1. CGNAT distorts IPv4 measurements**

Many ISPs — particularly mobile operators and smaller broadband providers
facing IPv4 exhaustion — put residential customers behind
[Carrier-Grade NAT (CGNAT)](https://en.wikipedia.org/wiki/Carrier-grade_NAT).
Under CGNAT your traffic shares a public IPv4 address with dozens or hundreds
of other subscribers. The NAT translation adds latency, the shared state
tables introduce congestion under load, and the oversubscription of the public
IP can cap your effective throughput well below your actual link capacity.
IPv6 traffic bypasses CGNAT entirely — each subscriber gets a dedicated prefix
and a direct, unencumbered path to the internet. A noticeably higher speed or
lower latency on `--ipv6` is a strong indicator that CGNAT is degrading your
IPv4 performance.

**2. Asymmetric routing**

IPv4 and IPv6 traffic often follow completely different paths through an ISP's
network and across peering points. An ISP may have well-provisioned IPv6
peering with a content provider but congested or indirect IPv4 transit, or
vice versa. Running both tests against the same server reveals whether the two
address families are treated equally end-to-end. Significant differences in
latency or throughput between the two runs point to a routing or peering
problem on one of the paths.

**3. Confirming native IPv6 vs. tunnelled IPv6**

Some ISPs advertise IPv6 support but deliver it over a tunnel (6in4, 6rd, DS-Lite).
Tunnelled IPv6 carries encapsulation overhead and the IPv4 tunnel endpoint
becomes a bottleneck. Comparing `--ipv6` results against IPv4 can reveal
whether your IPv6 is native (should be equal or better) or tunnelled (often
slower, higher latency).

---

### How to compare

```sh
# Run both back to back against the same server
speedtest-cli --simple --server 1234
speedtest-cli --simple --server 1234 --ipv6
```

Note the origin IP in each run — the IPv4 run will show a public IPv4 address
(or a CGNAT address in the `100.64.0.0/10` range if you are behind CGNAT),
while the IPv6 run will show your delegated IPv6 prefix.

---

### Technical details

When `--ipv6` is specified, **all** connections are forced over IPv6:

| Connection | Endpoint |
|---|---|
| Configuration fetch | `ipv6.speedtest.net` |
| Server list fetch | `ipv6.speedtest.net` |
| Latency probes | test server AAAA record |
| Download threads | test server AAAA record |
| Upload threads | test server AAAA record |

DNS resolution uses the system resolver as normal; the address family is
forced to `AF_INET6` at the socket level via a custom
`urllib.request.OpenerDirector`.

`ipv6.speedtest.net` is Ookla's dedicated endpoint backed by
`dualstack.zd.map.fastly.net`, with guaranteed AAAA records.

> `--ipv6` and `--secure` can be combined freely.

---

## Throughput tuning

The original code was written for ADSL-era links. This port retunes the
measurement engine for fast symmetric connections without hammering the
Ookla servers with excessive requests:

| Parameter | Original | This port | Rationale |
|---|---|---|---|
| Download read chunk | 10 KB | 256 KB | Reduces syscall and GIL overhead at high throughput |
| Concurrent thread queue depth | 6 | 16 (default), up to 32 via `--threads` | Saturates gigabit without being aggressive toward the server |
| Upload payload sizes | 250 KB, 500 KB | 4 MB, 8 MB | Each chunk overlaps meaningfully with concurrent threads |
| Upload request count | 50 | 20 | Fewer, larger requests — avoids Ookla rate-limiting |

> **GIL ceiling:** past ~2–3 Gbps the CPython GIL limits throughput
> regardless of thread count or chunk size. For genuine 10 Gbps benchmarking
> use [iperf3](https://software.es.net/iperf/).

---

## Known limitations

- **`--source`** is IPv4-only (socket-level bind). Has no effect with `--ipv6`.
- **`--share`** submits to the speedtest.net API. The API endpoint may not be
  reachable over IPv6 depending on Ookla's infrastructure.
- **`--mini`** is not affected by `--ipv6`; the Mini server URL is used as-is.
- **GIL ceiling** at ~2–3 Gbps — see Throughput tuning above.

---

## Tested platforms

| Platform | Python |
|---|---|
| FreeBSD 15 | 3.11 |
| RHEL | 3.11+ |
| Linux (general) | 3.11+ |

---

## Changes from the original

### Python 3 port

- Requires Python 3.11+; all Python 2 compatibility shims removed
- `urllib2`, `httplib`, `Queue`, `urlparse` → Python 3 stdlib equivalents
- `xml.etree.cElementTree` → `xml.etree.ElementTree` (merged since 3.3)
- `root.getiterator()` → `root.iter()` (removed in Python 3.9)
- `thread.isAlive()` → `thread.is_alive()`
- `threading.Thread.__init__(self)` → `super().__init__()`
- `xml.dom.minidom` fallback for Python < 2.5 removed
- `IOError` → `OSError`
- Default mutable argument `headers={}` fixed to `headers=None`
- `socket._GLOBAL_DEFAULT_TIMEOUT` sentinel translated to `None` before
  calling `socket.settimeout()` (which does not accept the sentinel directly,
  unlike `socket.create_connection()`)

### IPv6 support

- `--ipv6` flag added
- Custom `urllib.request.OpenerDirector` with `AF_INET6`-only
  `HTTPConnection` / `HTTPSConnection` subclasses
- All speedtest.net endpoints switch to `ipv6.speedtest.net` when `--ipv6`
  is active

### Throughput tuning

- Read chunk: 10 KB → 256 KB
- Thread queue depth: 6 → 32
- Upload payloads: 4 MB and 8 MB only, 20 requests total

---

## License

Apache License 2.0 — Copyright 2012–2015 Matt Martz.
See the source file header for the full licence text.

---

*2026 — Modified by Rui Ribeiro + Claude*
