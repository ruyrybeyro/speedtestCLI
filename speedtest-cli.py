#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
# Copyright 2012-2015 Matt Martz
# All Rights Reserved.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.
#
# Python 3.11+ port — all Python 2 compatibility shims removed.

import os
import re
import sys
import math
import signal
import socket
import timeit
import platform
import threading
from hashlib import md5
from queue import Queue
from argparse import ArgumentParser as ArgParser
from urllib.request import (urlopen, Request, AbstractHTTPHandler,
                            HTTPHandler, HTTPSHandler, OpenerDirector,
                            UnknownHandler, HTTPDefaultErrorHandler,
                            HTTPRedirectHandler, HTTPErrorProcessor)
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, parse_qs
from http.client import HTTPConnection, HTTPSConnection
import xml.etree.ElementTree as ET

__version__ = '0.3.4'

# Some global variables we use
user_agent: str | None = None
source: str | None = None
shutdown_event: threading.Event | None = None
scheme = 'http'
use_ipv6 = False

# Used for bound_interface
socket_socket = socket.socket


# ---------------------------------------------------------------------------
# IPv6-aware HTTP connection classes
#
# HTTPConnection.connect() calls socket.create_connection(), which by default
# tries AF_INET first (and may never reach AF_INET6 depending on the OS happy-
# eyeballs implementation).  Subclassing and overriding connect() is the
# standard way to force a specific address family without touching DNS — the
# hostname is still resolved by getaddrinfo() inside create_connection(), we
# just filter the results to INET6 only.
# ---------------------------------------------------------------------------

def _connect_ipv6(host: str, port: int) -> tuple:
    """Return a (socket, sockaddr) pair for an AF_INET6 TCP connection.

    Strict IPv6 only — all URLs passed to this path use ipv6.speedtest.net
    which is guaranteed to have AAAA records.
    """
    infos = socket.getaddrinfo(host, port, socket.AF_INET6, socket.SOCK_STREAM)
    if not infos:
        raise OSError('No IPv6 address found for host %r' % host)
    af, socktype, proto, _canonname, sockaddr = infos[0]
    return socket.socket(af, socktype, proto), sockaddr


def _st_url(path: str) -> str:
    """Return a scheme-relative speedtest.net URL for the given path.

    Uses ipv6.speedtest.net when --ipv6 is active, www.speedtest.net otherwise.
    The leading '://' is kept so build_request() can prepend the scheme.
    """
    host = 'ipv6.speedtest.net' if use_ipv6 else 'www.speedtest.net'
    return '://%s%s' % (host, path)


def _resolve_timeout(timeout) -> float | None:
    """Normalise an HTTPConnection timeout value for socket.settimeout().

    HTTPConnection.timeout is initialised to socket._GLOBAL_DEFAULT_TIMEOUT,
    a plain sentinel object.  socket.create_connection() handles that sentinel
    internally, but socket.settimeout() does not — it only accepts None, 0, or
    a numeric value.  Translate the sentinel to None (= block indefinitely,
    honouring the process-wide default set via socket.setdefaulttimeout()).
    """
    if timeout is socket._GLOBAL_DEFAULT_TIMEOUT:
        return None
    return timeout


class IPv6HTTPConnection(HTTPConnection):
    """HTTPConnection that connects over IPv6 only."""

    def connect(self):
        sock, sockaddr = _connect_ipv6(self.host, self.port or 80)
        sock.settimeout(_resolve_timeout(self.timeout))
        sock.connect(sockaddr)
        self.sock = sock


class IPv6HTTPSConnection(HTTPSConnection):
    """HTTPSConnection that connects over IPv6 only."""

    def connect(self):
        import ssl
        raw_sock, sockaddr = _connect_ipv6(self.host, self.port or 443)
        raw_sock.settimeout(_resolve_timeout(self.timeout))
        raw_sock.connect(sockaddr)
        ctx = (self._context
               if hasattr(self, '_context') and self._context
               else ssl.create_default_context())
        self.sock = ctx.wrap_socket(
            raw_sock,
            server_hostname=getattr(self, '_server_hostname', None) or self.host,
        )


# ---------------------------------------------------------------------------
# IPv6 urllib opener
#
# urllib's HTTPHandler/HTTPSHandler internally call http.client's
# HTTPConnection/HTTPSConnection.  We subclass those handlers and override
# http_open / https_open to substitute our IPv6-aware connection classes,
# then build a standalone OpenerDirector from that handler set.
#
# All urlopen() call sites stay unchanged — they call the module-level
# do_urlopen() wrapper below, which routes to this opener when use_ipv6 is
# set.
# ---------------------------------------------------------------------------

class _IPv6HTTPHandler(AbstractHTTPHandler):
    def http_open(self, req):
        return self.do_open(IPv6HTTPConnection, req)

    http_request = AbstractHTTPHandler.do_request_


class _IPv6HTTPSHandler(AbstractHTTPHandler):
    def https_open(self, req):
        return self.do_open(IPv6HTTPSConnection, req)

    https_request = AbstractHTTPHandler.do_request_


def _build_ipv6_opener() -> OpenerDirector:
    """Build a urllib OpenerDirector that forces all connections to IPv6."""
    opener = OpenerDirector()
    for handler in (
        UnknownHandler(),
        _IPv6HTTPHandler(),
        _IPv6HTTPSHandler(),
        HTTPDefaultErrorHandler(),
        HTTPRedirectHandler(),
        HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


_ipv6_opener: OpenerDirector | None = None


def do_urlopen(request, **kwargs):
    """Drop-in replacement for urlopen().

    Routes through the IPv6 opener when use_ipv6 is True, otherwise falls
    back to the standard urlopen().  All call sites use this function so
    no other code needs to change.
    """
    global _ipv6_opener
    if use_ipv6:
        if _ipv6_opener is None:
            _ipv6_opener = _build_ipv6_opener()
        return _ipv6_opener.open(request, **kwargs)
    return urlopen(request, **kwargs)


def bound_socket(*args, **kwargs):
    """Bind socket to a specified source IP address"""

    global source
    sock = socket_socket(*args, **kwargs)
    sock.bind((source, 0))
    return sock


def distance(origin: tuple, destination: tuple) -> float:
    """Determine distance between 2 sets of [lat,lon] in km"""

    lat1, lon1 = origin
    lat2, lon2 = destination
    radius = 6371  # km

    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) * math.sin(dlat / 2) +
         math.cos(math.radians(lat1)) *
         math.cos(math.radians(lat2)) * math.sin(dlon / 2) *
         math.sin(dlon / 2))
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return radius * c


def build_user_agent() -> str:
    """Build a Mozilla/5.0 compatible User-Agent string"""

    global user_agent
    if user_agent:
        return user_agent

    ua_tuple = (
        'Mozilla/5.0',
        '(%s; U; %s; en-us)' % (platform.system(), platform.architecture()[0]),
        'Python/%s' % platform.python_version(),
        '(KHTML, like Gecko)',
        'speedtest-cli/%s' % __version__
    )
    user_agent = ' '.join(ua_tuple)
    return user_agent


def build_request(url: str, data: bytes | None = None, headers: dict | None = None) -> Request:
    """Build a urllib.request Request object.

    Automatically adds a User-Agent header to all requests.
    """

    if headers is None:
        headers = {}

    if url[0] == ':':
        schemed_url = '%s%s' % (scheme, url)
    else:
        schemed_url = url

    headers['User-Agent'] = user_agent
    return Request(schemed_url, data=data, headers=headers)


def catch_request(request: Request) -> tuple:
    """Helper function to catch common exceptions encountered when
    establishing a connection with a HTTP/HTTPS request.
    """

    try:
        uh = do_urlopen(request)
        return uh, False
    except (HTTPError, URLError, socket.error) as e:
        return None, e


class FileGetter(threading.Thread):
    """Thread class for retrieving a URL"""

    def __init__(self, url: str, start: float):
        self.url = url
        self.result: list[int] = []
        self.starttime = start
        super().__init__()

    def run(self):
        self.result = [0]
        try:
            if (timeit.default_timer() - self.starttime) <= 10:
                request = build_request(self.url)
                f = do_urlopen(request)
                while not shutdown_event.is_set():
                    chunk = f.read(10240)
                    self.result.append(len(chunk))
                    if not chunk:
                        break
                f.close()
        except OSError:
            pass


def downloadSpeed(files: list, quiet: bool = False) -> float:
    """Launch FileGetter threads and calculate download speeds"""

    start = timeit.default_timer()

    def producer(q, files):
        for file in files:
            thread = FileGetter(file, start)
            thread.start()
            q.put(thread, True)
            if not quiet and not shutdown_event.is_set():
                sys.stdout.write('.')
                sys.stdout.flush()

    finished = []

    def consumer(q, total_files):
        while len(finished) < total_files:
            thread = q.get(True)
            while thread.is_alive():
                thread.join(timeout=0.1)
            finished.append(sum(thread.result))
            del thread

    q = Queue(6)
    prod_thread = threading.Thread(target=producer, args=(q, files))
    cons_thread = threading.Thread(target=consumer, args=(q, len(files)))
    start = timeit.default_timer()
    prod_thread.start()
    cons_thread.start()
    while prod_thread.is_alive():
        prod_thread.join(timeout=0.1)
    while cons_thread.is_alive():
        cons_thread.join(timeout=0.1)
    return sum(finished) / (timeit.default_timer() - start)


class FilePutter(threading.Thread):
    """Thread class for putting a URL"""

    def __init__(self, url: str, start: float, size: int):
        self.url = url
        chars = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        data = chars * (int(round(int(size) / 36.0)))
        self.data = ('content1=%s' % data[0:int(size) - 9]).encode()
        del data
        self.result: int | None = None
        self.starttime = start
        super().__init__()

    def run(self):
        try:
            if ((timeit.default_timer() - self.starttime) <= 10 and
                    not shutdown_event.is_set()):
                request = build_request(self.url, data=self.data)
                f = do_urlopen(request)
                f.read(11)
                f.close()
                self.result = len(self.data)
            else:
                self.result = 0
        except OSError:
            self.result = 0


def uploadSpeed(url: str, sizes: list, quiet: bool = False) -> float:
    """Launch FilePutter threads and calculate upload speeds"""

    start = timeit.default_timer()

    def producer(q, sizes):
        for size in sizes:
            thread = FilePutter(url, start, size)
            thread.start()
            q.put(thread, True)
            if not quiet and not shutdown_event.is_set():
                sys.stdout.write('.')
                sys.stdout.flush()

    finished = []

    def consumer(q, total_sizes):
        while len(finished) < total_sizes:
            thread = q.get(True)
            while thread.is_alive():
                thread.join(timeout=0.1)
            finished.append(thread.result)
            del thread

    q = Queue(6)
    prod_thread = threading.Thread(target=producer, args=(q, sizes))
    cons_thread = threading.Thread(target=consumer, args=(q, len(sizes)))
    start = timeit.default_timer()
    prod_thread.start()
    cons_thread.start()
    while prod_thread.is_alive():
        prod_thread.join(timeout=0.1)
    while cons_thread.is_alive():
        cons_thread.join(timeout=0.1)
    return sum(finished) / (timeit.default_timer() - start)


def getConfig() -> dict | None:
    """Download the speedtest.net configuration and return only the data
    we are interested in.
    """

    request = build_request(_st_url('/speedtest-config.php'))
    uh, e = catch_request(request)
    if e:
        print('Could not retrieve speedtest.net configuration: %s' % e)
        sys.exit(1)
    configxml_chunks = []
    while True:
        chunk = uh.read(10240)
        configxml_chunks.append(chunk)
        if not chunk:
            break
    if int(uh.code) != 200:
        return None
    uh.close()
    try:
        root = ET.fromstring(b''.join(configxml_chunks))
        config = {
            'client': root.find('client').attrib,
            'times': root.find('times').attrib,
            'download': root.find('download').attrib,
            'upload': root.find('upload').attrib,
        }
    except ET.ParseError:
        print('Failed to parse speedtest.net configuration')
        sys.exit(1)
    return config


class SpeedtestCliServerListError(Exception):
    """Internal exception to signal moving on to the next server-list URL"""


def closestServers(client: dict, all: bool = False) -> list:
    """Determine the 5 closest speedtest.net servers based on geographic distance"""

    urls = [
        _st_url('/speedtest-servers-static.php'),
        _st_url('/speedtest-servers.php'),
    ]
    errors = []
    servers: dict[float, list] = {}

    for url in urls:
        try:
            request = build_request(url)
            uh, e = catch_request(request)
            if e:
                errors.append('%s' % e)
                raise SpeedtestCliServerListError
            serversxml_chunks = []
            while True:
                chunk = uh.read(10240)
                serversxml_chunks.append(chunk)
                if not chunk:
                    break
            if int(uh.code) != 200:
                uh.close()
                raise SpeedtestCliServerListError
            uh.close()
            try:
                root = ET.fromstring(b''.join(serversxml_chunks))
                # iter() replaces the deprecated getiterator()
                elements = root.iter('server')
            except ET.ParseError:
                raise SpeedtestCliServerListError
            for server in elements:
                attrib = dict(server.attrib)
                d = distance(
                    [float(client['lat']), float(client['lon'])],
                    [float(attrib.get('lat')), float(attrib.get('lon'))]
                )
                attrib['d'] = d
                servers.setdefault(d, []).append(attrib)
        except SpeedtestCliServerListError:
            continue

        if servers:
            break

    if not servers:
        print('Failed to retrieve list of speedtest.net servers:\n\n %s' %
              '\n'.join(errors))
        sys.exit(1)

    closest = []
    for d in sorted(servers.keys()):
        for s in servers[d]:
            closest.append(s)
            if len(closest) == 5 and not all:
                break
        else:
            continue
        break

    return closest


def getBestServer(servers: list) -> dict:
    """Perform latency requests to determine the lowest-latency server.

    When use_ipv6 is True the latency probe connections are forced over IPv6.
    DNS resolution is left to the OS (getaddrinfo inside the connection class)
    so it works regardless of whether the hostname resolves to AAAA only or
    both A and AAAA.
    """

    results: dict[float, dict] = {}
    for server in servers:
        cum = []
        url = '%s/latency.txt' % os.path.dirname(server['url'])
        urlparts = urlparse(url)
        for _ in range(3):
            try:
                if urlparts.scheme == 'https':
                    h = (IPv6HTTPSConnection if use_ipv6 else HTTPSConnection)(urlparts.netloc)
                else:
                    h = (IPv6HTTPConnection if use_ipv6 else HTTPConnection)(urlparts.netloc)
                headers = {'User-Agent': user_agent}
                start = timeit.default_timer()
                h.request("GET", urlparts.path, headers=headers)
                r = h.getresponse()
                total = timeit.default_timer() - start
            except (HTTPError, URLError, socket.error):
                cum.append(3600)
                continue
            text = r.read(9)
            if int(r.status) == 200 and text == b'test=test':
                cum.append(total)
            else:
                cum.append(3600)
            h.close()
        avg = round((sum(cum) / 6) * 1000, 3)
        results[avg] = server
    fastest = sorted(results.keys())[0]
    best = results[fastest]
    best['latency'] = fastest
    return best


def ctrl_c(signum, frame):
    """Catch Ctrl-C and set the shutdown event for threaded operations"""

    global shutdown_event
    shutdown_event.set()
    raise SystemExit('\nCancelling...')


def version():
    """Print the version and exit"""

    raise SystemExit(__version__)


def speedtest():
    """Run the full speedtest.net test"""

    global shutdown_event, source, scheme, use_ipv6
    shutdown_event = threading.Event()

    signal.signal(signal.SIGINT, ctrl_c)

    description = (
        'Command line interface for testing internet bandwidth using '
        'speedtest.net.\n'
        '------------------------------------------------------------'
        '--------------\n'
        'https://github.com/sivel/speedtest-cli'
    )

    parser = ArgParser(description=description)
    parser.add_argument('--bytes', dest='units', action='store_const',
                        const=('byte', 1), default=('bit', 8),
                        help='Display values in bytes instead of bits. Does '
                             'not affect the image generated by --share')
    parser.add_argument('--share', action='store_true',
                        help='Generate and provide a URL to the speedtest.net '
                             'share results image')
    parser.add_argument('--simple', action='store_true',
                        help='Suppress verbose output, only show basic '
                             'information')
    parser.add_argument('--list', action='store_true',
                        help='Display a list of speedtest.net servers '
                             'sorted by distance')
    parser.add_argument('--server',
                        help='Specify a server ID to test against')
    parser.add_argument('--mini',
                        help='URL of the Speedtest Mini server')
    parser.add_argument('--source',
                        help='Source IP address to bind to')
    parser.add_argument('--timeout', default=10, type=int,
                        help='HTTP timeout in seconds. Default 10')
    parser.add_argument('--secure', action='store_true',
                        help='Use HTTPS instead of HTTP when communicating '
                             'with speedtest.net operated servers')
    parser.add_argument('--version', action='store_true',
                        help='Show the version number and exit')
    parser.add_argument('--ipv6', action='store_true',
                        help='Run the test over IPv6 using ipv6.speedtest.net. '
                             'All connections (config, server list, latency '
                             'probes, download, upload) are forced to IPv6.')

    args = parser.parse_args()

    if args.version:
        version()

    socket.setdefaulttimeout(args.timeout)
    build_user_agent()

    if args.source:
        source = args.source
        socket.socket = bound_socket

    if args.secure:
        scheme = 'https'

    if args.ipv6:
        use_ipv6 = True

    if not args.simple:
        print('Retrieving speedtest.net configuration...')
    try:
        config = getConfig()
    except URLError:
        print('Cannot retrieve speedtest configuration')
        sys.exit(1)

    if not args.simple:
        print('Retrieving speedtest.net server list...')
    if args.list or args.server:
        servers = closestServers(config['client'], True)
        if args.list:
            server_lines = [
                ('%(id)4s) %(sponsor)s (%(name)s, %(country)s) '
                 '[%(d)0.2f km]' % server)
                for server in servers
            ]
            print('\n'.join(server_lines))
            sys.exit(0)
    else:
        servers = closestServers(config['client'])

    if not args.simple:
        print('Testing from %(isp)s (%(ip)s)...' % config['client'])

    if args.server:
        try:
            best = getBestServer(
                [x for x in servers if x['id'] == args.server]
            )
        except IndexError:
            print('Invalid server ID')
            sys.exit(1)
    elif args.mini:
        name, ext = os.path.splitext(args.mini)
        url = os.path.dirname(args.mini) if ext else args.mini
        urlparts = urlparse(url)
        try:
            request = build_request(args.mini)
            f = do_urlopen(request)
        except Exception:
            print('Invalid Speedtest Mini URL')
            sys.exit(1)
        else:
            text = f.read()
            f.close()
        extension = re.findall('upload_extension: "([^"]+)"', text.decode())
        if not extension:
            for ext in ['php', 'asp', 'aspx', 'jsp']:
                try:
                    request = build_request(
                        '%s/speedtest/upload.%s' % (args.mini, ext)
                    )
                    f = do_urlopen(request)
                except Exception:
                    pass
                else:
                    data = f.read().strip()
                    if (f.code == 200 and
                            len(data.splitlines()) == 1 and
                            re.match(b'size=[0-9]', data)):
                        extension = [ext]
                        break
        if not urlparts or not extension:
            print('Please provide the full URL of your Speedtest Mini server')
            sys.exit(1)
        servers = [{
            'sponsor': 'Speedtest Mini',
            'name': urlparts.netloc,
            'd': 0,
            'url': '%s/speedtest/upload.%s' % (url.rstrip('/'), extension[0]),
            'latency': 0,
            'id': 0,
        }]
        try:
            best = getBestServer(servers)
        except Exception:
            best = servers[0]
    else:
        if not args.simple:
            print('Selecting best server based on latency...')
        best = getBestServer(servers)

    if not args.simple:
        print(('Hosted by %(sponsor)s (%(name)s) [%(d)0.2f km]: '
               '%(latency)s ms' % best))
    else:
        print('Ping: %(latency)s ms' % best)

    sizes = [350, 500, 750, 1000, 1500, 2000, 2500, 3000, 3500, 4000]
    urls = [
        '%s/random%sx%s.jpg' % (os.path.dirname(best['url']), size, size)
        for size in sizes
        for _ in range(4)
    ]
    if not args.simple:
        print('Testing download speed', end='')
    dlspeed = downloadSpeed(urls, args.simple)
    if not args.simple:
        print()
    print('Download: %0.2f M%s/s' %
          ((dlspeed / 1000 / 1000) * args.units[1], args.units[0]))

    sizesizes = [
        int(.25 * 1000 * 1000),
        int(.5 * 1000 * 1000),
        int(1 * 1000 * 1000),
        int(2 * 1000 * 1000),
    ]
    upload_sizes = [size for size in sizesizes for _ in range(25)]
    if not args.simple:
        print('Testing upload speed', end='')
    ulspeed = uploadSpeed(best['url'], upload_sizes, args.simple)
    if not args.simple:
        print()
    print('Upload: %0.2f M%s/s' %
          ((ulspeed / 1000 / 1000) * args.units[1], args.units[0]))

    if args.share and args.mini:
        print('Cannot generate a speedtest.net share results image while '
              'testing against a Speedtest Mini server')
    elif args.share:
        dlspeedk = int(round((dlspeed / 1000) * 8, 0))
        ping = int(round(best['latency'], 0))
        ulspeedk = int(round((ulspeed / 1000) * 8, 0))

        apiData = [
            'download=%s' % dlspeedk,
            'ping=%s' % ping,
            'upload=%s' % ulspeedk,
            'promo=',
            'startmode=%s' % 'pingselect',
            'recommendedserverid=%s' % best['id'],
            'accuracy=%s' % 1,
            'serverid=%s' % best['id'],
            'hash=%s' % md5(
                ('%s-%s-%s-%s' % (ping, ulspeedk, dlspeedk, '297aae72'))
                .encode()
            ).hexdigest(),
        ]

        headers = {'Referer': 'http://c.speedtest.net/flash/speedtest.swf'}
        request = build_request(
            _st_url('/api/api.php'),
            data='&'.join(apiData).encode(),
            headers=headers,
        )
        f, e = catch_request(request)
        if e:
            print('Could not submit results to speedtest.net: %s' % e)
            sys.exit(1)
        response = f.read()
        code = f.code
        f.close()

        if int(code) != 200:
            print('Could not submit results to speedtest.net')
            sys.exit(1)

        qsargs = parse_qs(response.decode())
        resultid = qsargs.get('resultid')
        if not resultid or len(resultid) != 1:
            print('Could not submit results to speedtest.net')
            sys.exit(1)

        print('Share results: %s://www.speedtest.net/result/%s.png' %
              (scheme, resultid[0]))


def main():
    try:
        speedtest()
    except KeyboardInterrupt:
        print('\nCancelling...')


if __name__ == '__main__':
    main()

# vim:ts=4:sw=4:expandtab
