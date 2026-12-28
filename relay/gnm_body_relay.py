#!/usr/bin/env python3
"""GNM Body Tracker relay: browser (WebSocket) -> VMC / OSC / JSON over UDP.

The GNM Body Tracker web page can't send UDP itself, so it streams the body
pose to this small program, which forwards it to other apps. Only Python 3 is
needed (no installs). It can run next to the face tracker's relay.

Run:   python3 gnm_body_relay.py
Then in the web page tick "Send to apps". Change outputs in the page's
Outputs menu (applied live) or with the options below.

VMC protocol (OSC, default 127.0.0.1:39539), as bundles:
  /VMC/Ext/OK          i                1 while a person is tracked
  /VMC/Ext/T           f                time in seconds
  /VMC/Ext/Root/Pos    s f f f f f f f  "root" px py pz qx qy qz qw
  /VMC/Ext/Bone/Pos    s f f f f f f f  Unity humanoid bone name, local
                                        position + local rotation relative to
                                        a T-pose (Unity axes: left-handed, y up)
  For VMC receivers: Unity (EVMC4U), Unreal Engine (VMC4UE), Blender, Warudo,
  VSeeFace, VNyan, ...

Body OSC (default 127.0.0.1:8340, prefix /body):
  /body/found               i        1 = person tracked, 0 = lost
  /body/joint/<joint>       f f f f  local rotation quaternion w x y z
  /body/euler/<joint>       f f f    local rotation, degrees (x bend, y turn, z tilt)
  /body/pos/<joint>         f f f    joint position, metres (floor at y = 0)
  /body/landmark/<name>     f f f f  MediaPipe landmark x y z (metres) + visibility
  /body/root                f f f    position on the floor relative to the start
  Axes are GNM's: x = the person's left, y = up, z = forward (out of the chest).
  Joints: hips spine_1 spine_2 spine_3 neck head left_shoulder left_arm
  left_elbow left_hand left_hand_index_1 ... left_leg left_knee left_foot
  left_toe_base (and right_...), 64 in all.

JSON over UDP: the page's whole message, one packet per frame.

Options:
  --vmc HOST:PORT / --no-vmc     VMC target (default 127.0.0.1:39539)
  --osc HOST:PORT / --no-osc     Body OSC target (default 127.0.0.1:8340)
  --prefix /body                 Body OSC address prefix
  --udp HOST:PORT                Also send JSON over UDP (off unless given)
  --ws-port N                    WebSocket port for the page (default 9981)
  --allow-origin URL             Extra web page origin allowed to connect
  --quiet                        No live status line

OSC in (control the web page from Max, TouchOSC, etc.):
  --osc-in HOST:PORT  Listen for OSC (default 127.0.0.1:9991). Every address
                      the page accepts is in its OSC map (Outputs menu ->
                      Download OSC map). Use 0.0.0.0:9991 for other devices.
  --no-osc-in         Don't listen.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import re
import socket
import struct
import sys
import time

# --------------------------------------------------------------------------
# OSC encoding (no dependencies)
# --------------------------------------------------------------------------

def _osc_str(s: str) -> bytes:
  b = s.encode() + b'\0'
  return b + b'\0' * (-len(b) % 4)


def osc_message(address: str, *args) -> bytes:
  tags, data = ',', b''
  for a in args:
    if isinstance(a, bool):
      tags += 'T' if a else 'F'
    elif isinstance(a, int):
      tags += 'i'; data += struct.pack('>i', a)
    elif isinstance(a, float):
      tags += 'f'; data += struct.pack('>f', a)
    else:
      tags += 's'; data += _osc_str(str(a))
  return _osc_str(address) + _osc_str(tags) + data


def osc_bundle(messages: list[bytes]) -> bytes:
  out = _osc_str('#bundle') + struct.pack('>Q', 1)  # 1 = "immediately"
  for m in messages:
    out += struct.pack('>i', len(m)) + m
  return out



MP_NAMES = ['nose', 'left_eye_inner', 'left_eye', 'left_eye_outer', 'right_eye_inner', 'right_eye', 'right_eye_outer',
            'left_ear', 'right_ear', 'mouth_left', 'mouth_right', 'left_shoulder', 'right_shoulder', 'left_elbow',
            'right_elbow', 'left_wrist', 'right_wrist', 'left_pinky', 'right_pinky', 'left_index', 'right_index',
            'left_thumb', 'right_thumb', 'left_hip', 'right_hip', 'left_knee', 'right_knee', 'left_ankle',
            'right_ankle', 'left_heel', 'right_heel', 'left_foot_index', 'right_foot_index']


def _f(v) -> float:
  try:
    v = float(v)
  except (TypeError, ValueError):
    return 0.0
  return v if v == v and abs(v) < 1e9 else 0.0


def vmc_bundle(frame: dict, t0: float) -> bytes | None:
  vmc = frame.get('vmc')
  if not frame.get('found') or not isinstance(vmc, dict):
    return osc_bundle([osc_message('/VMC/Ext/OK', 0), osc_message('/VMC/Ext/T', float(time.time() - t0))])
  msgs = [osc_message('/VMC/Ext/OK', 1), osc_message('/VMC/Ext/T', float(time.time() - t0))]
  root = vmc.get('root') or [0, 0, 0]
  msgs.append(osc_message('/VMC/Ext/Root/Pos', 'root', *[_f(v) for v in root[:3]], 0.0, 0.0, 0.0, 1.0))
  for b in vmc.get('bones') or []:
    if isinstance(b, list) and len(b) == 8 and isinstance(b[0], str):
      msgs.append(osc_message('/VMC/Ext/Bone/Pos', b[0][:40], *[_f(v) for v in b[1:]]))
  return osc_bundle(msgs)


def body_osc_messages(frame: dict, o: dict) -> list[bytes]:
  pre = o['prefix']
  if not frame.get('found'):
    return [osc_message(f'{pre}/found', 0)]
  msgs = [osc_message(f'{pre}/found', 1)]
  names = [str(n)[:40] for n in frame.get('names') or []]
  if o['rot']:
    for n, q in zip(names, frame.get('rot') or []):
      msgs.append(osc_message(f'{pre}/joint/{n}', *[_f(v) for v in q[:4]]))
  if o['euler']:
    for n, e in zip(names, frame.get('euler') or []):
      msgs.append(osc_message(f'{pre}/euler/{n}', *[_f(v) for v in e[:3]]))
  if o['pos']:
    for n, p in zip(names, frame.get('pos') or []):
      msgs.append(osc_message(f'{pre}/pos/{n}', *[_f(v) for v in p[:3]]))
  if o['landmarks']:
    for n, p in zip(MP_NAMES, frame.get('landmarks') or []):
      msgs.append(osc_message(f'{pre}/landmark/{n}', *[_f(v) for v in p[:4]]))
  if frame.get('root'):
    msgs.append(osc_message(f'{pre}/root', *[_f(v) for v in frame['root'][:3]]))
  return msgs


class Relay:
  """All outputs, driven by one settings dict that the web page can change."""

  def __init__(self, cfg: dict):
    self.cfg = cfg
    self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    self.t0 = time.time()

  def _send(self, data: bytes, host: str, port: int):
    try: self.sock.sendto(data, (host, port))
    except (OSError, socket.gaierror): pass

  def frame(self, raw: str, frame: dict):
    c = self.cfg
    if c['udp']['on']:
      self._send(raw.encode(), c['udp']['host'], c['udp']['port'])
    if c['vmc']['on']:
      b = vmc_bundle(frame, self.t0)
      if b: self._send(b, c['vmc']['host'], c['vmc']['port'])
    o = c['osc']
    if o['on']:
      for m in body_osc_messages(frame, o):   # individual messages: most receivers prefer them to bundles
        self._send(m, o['host'], o['port'])

  def describe(self) -> list[str]:
    c, out = self.cfg, []
    if c['vmc']['on']:
      v = c['vmc']; out.append(f"VMC -> {v['host']}:{v['port']}" + ('  (with fingers)' if v['fingers'] else '') + ('  (root motion)' if v['root'] else ''))
    if c['osc']['on']:
      o = c['osc']; kinds = ', '.join(k for k in ('rot', 'euler', 'pos', 'landmarks') if o[k]) or 'found only'
      out.append(f"Body OSC {o['prefix']}/... ({kinds}) -> {o['host']}:{o['port']}")
    if c['udp']['on']:
      out.append(f"JSON over UDP -> {c['udp']['host']}:{c['udp']['port']}")
    return out or ['(all outputs off)']


_HOST_RE = re.compile(r'^[A-Za-z0-9.\-:]{1,253}$')


def merge_config(cfg: dict, new: dict) -> dict:
  """Applies settings sent by the page, checking every value."""
  def host(v, old): return v if isinstance(v, str) and _HOST_RE.match(v) else old
  def port(v, old):
    try: v = int(v)
    except (TypeError, ValueError): return old
    return v if 1 <= v <= 65535 else old
  out = json.loads(json.dumps(cfg))
  for key in ('vmc', 'osc', 'udp'):
    src = new.get(key)
    if not isinstance(src, dict): continue
    dst = out[key]
    if 'on' in src: dst['on'] = bool(src['on'])
    if 'host' in src: dst['host'] = host(src['host'], dst['host'])
    if 'port' in src: dst['port'] = port(src['port'], dst['port'])
  v, nv = out['vmc'], new.get('vmc') or {}
  for k in ('fingers', 'root'):
    if k in nv: v[k] = bool(nv[k])
  o, no = out['osc'], new.get('osc') or {}
  for k in ('rot', 'euler', 'pos', 'landmarks'):
    if k in no: o[k] = bool(no[k])
  if 'prefix' in no:
    pre = '/' + re.sub(r'[^A-Za-z0-9_/\-]', '', str(no['prefix'])).strip('/')
    o['prefix'] = pre if pre != '/' else o['prefix']
  return out


# --------------------------------------------------------------------------
# Minimal WebSocket server (RFC 6455, text frames only)
# --------------------------------------------------------------------------

GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def ws_text_frame(text: str) -> bytes:
  data = text.encode()
  n = len(data)
  head = bytes([0x81, n]) if n < 126 else (bytes([0x81, 126]) + struct.pack('>H', n) if n < 65536 else bytes([0x81, 127]) + struct.pack('>Q', n))
  return head + data


DEFAULT_ORIGINS = ('https://pdaa.github.io',)


def origin_allowed(origin: str | None, extra) -> bool:
  """Only the GNM tracker pages (and local pages) may connect."""
  if not origin:
    return True   # non-browser clients
  if origin in DEFAULT_ORIGINS or origin in extra or origin == 'null':
    return True
  return bool(re.match(r'^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$', origin))


async def ws_handshake(reader, writer, extra_origins=()) -> bool:
  request = await reader.readuntil(b'\r\n\r\n')
  headers = {}
  for line in request.decode('latin1').split('\r\n')[1:]:
    if ':' in line:
      k, v = line.split(':', 1)
      headers[k.strip().lower()] = v.strip()
  if not origin_allowed(headers.get('origin'), extra_origins):
    print(f"\nrefused a connection from {headers.get('origin')} (use --allow-origin to permit it)", flush=True)
    writer.write(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n')
    await writer.drain()
    return False
  key = headers.get('sec-websocket-key')
  if not key or 'websocket' not in headers.get('upgrade', '').lower():
    writer.write(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')
    await writer.drain()
    return False
  accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
  writer.write(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                'Connection: Upgrade\r\n'
                f'Sec-WebSocket-Accept: {accept}\r\n\r\n').encode())
  await writer.drain()
  return True


async def ws_frames(reader, writer):
  buf = b''
  while True:
    head = await reader.readexactly(2)
    fin, op = head[0] & 0x80, head[0] & 0x0F
    masked, n = head[1] & 0x80, head[1] & 0x7F
    if n == 126: n = struct.unpack('>H', await reader.readexactly(2))[0]
    elif n == 127: n = struct.unpack('>Q', await reader.readexactly(8))[0]
    mask = await reader.readexactly(4) if masked else b'\0\0\0\0'
    data = bytearray(await reader.readexactly(n))
    for i in range(n):
      data[i] ^= mask[i % 4]
    if op == 0x8:   # close
      writer.write(b'\x88\x00'); await writer.drain(); return
    if op == 0x9:   # ping -> pong
      writer.write(bytes([0x8A, len(data)]) + bytes(data)); await writer.drain(); continue
    if op in (0x1, 0x0):
      buf += bytes(data)
      if fin:
        yield buf.decode('utf-8', 'replace'); buf = b''


# --------------------------------------------------------------------------

def parse_target(s: str):
  host, port = s.rsplit(':', 1)
  return (host, int(port))



# ---- OSC IN: control the web page from other apps -------------------------
def _osc_read_str(data: bytes, i: int):
  j = data.index(b'\0', i)
  return data[i:j].decode('utf-8', 'replace'), (j + 4) & ~3


def osc_parse(data: bytes, out: list | None = None) -> list:
  """OSC packet -> [(address, [args])]; bundles are unpacked."""
  out = [] if out is None else out
  if data.startswith(b'#bundle\0'):
    i = 16
    while i + 4 <= len(data):
      n = struct.unpack('>i', data[i:i + 4])[0]; i += 4
      osc_parse(data[i:i + n], out); i += n
    return out
  addr, i = _osc_read_str(data, 0)
  if not addr.startswith('/'):
    return out
  args = []
  if i < len(data) and data[i:i + 1] == b',':
    tags, i = _osc_read_str(data, i)
    for t in tags[1:]:
      if t == 'i': args.append(struct.unpack('>i', data[i:i + 4])[0]); i += 4
      elif t == 'f': args.append(round(struct.unpack('>f', data[i:i + 4])[0], 6)); i += 4
      elif t == 'd': args.append(struct.unpack('>d', data[i:i + 8])[0]); i += 8
      elif t == 'h': args.append(struct.unpack('>q', data[i:i + 8])[0]); i += 8
      elif t in 'sS': v, i = _osc_read_str(data, i); args.append(v)
      elif t == 'T': args.append(True)
      elif t == 'F': args.append(False)
      elif t == 'N': args.append(None)
      elif t == 'b': n = struct.unpack('>i', data[i:i + 4])[0]; i = (i + 4 + n + 3) & ~3
      else: break
  out.append((addr, args))
  return out


class OscIn(asyncio.DatagramProtocol):
  """Receives OSC and passes each message to the connected web page(s)."""
  def __init__(self, clients: set, quiet: bool):
    self.clients, self.quiet, self.n = clients, quiet, 0

  def datagram_received(self, data, addr):
    try:
      msgs = osc_parse(data)
    except (ValueError, struct.error, IndexError):
      return
    for address, args in msgs:
      text = ws_text_frame(json.dumps({'type': 'osc', 'address': address, 'args': args}))
      for w in list(self.clients):
        try: w.write(text)
        except Exception: self.clients.discard(w)
      self.n += 1


def main():
  p = argparse.ArgumentParser(description='GNM Body Tracker relay (WebSocket -> VMC / OSC / UDP). '
                                          'All outputs can also be set from the web page (Outputs menu).')
  p.add_argument('--ws-port', type=int, default=9981)
  p.add_argument('--quiet', action='store_true')
  p.add_argument('--vmc', default='127.0.0.1:39539', metavar='HOST:PORT')
  p.add_argument('--no-vmc', action='store_true')
  p.add_argument('--osc', default='127.0.0.1:8340', metavar='HOST:PORT')
  p.add_argument('--no-osc', action='store_true')
  p.add_argument('--prefix', default='/body')
  p.add_argument('--udp', default=None, metavar='HOST:PORT', help='JSON over UDP (off unless given)')
  p.add_argument('--osc-in', default='127.0.0.1:9991', metavar='HOST:PORT',
                 help='Listen for OSC that controls the web page (default 127.0.0.1:9991; '
                      '0.0.0.0:9991 to accept it from other devices, e.g. a phone)')
  p.add_argument('--no-osc-in', action='store_true')
  p.add_argument('--allow-origin', action='append', default=[], metavar='URL',
                 help='Extra web page origin allowed to connect (default: pdaa.github.io and local pages)')
  a = p.parse_args()
  vh, vp = parse_target(a.vmc)
  oh, op = parse_target(a.osc)
  uh, up = parse_target(a.udp or '127.0.0.1:9001')
  cfg = merge_config({
      'vmc': {'on': True, 'host': '127.0.0.1', 'port': 39539, 'fingers': True, 'root': False},
      'osc': {'on': True, 'host': '127.0.0.1', 'port': 8340, 'prefix': '/body', 'rot': True, 'euler': False, 'pos': False, 'landmarks': False},
      'udp': {'on': False, 'host': '127.0.0.1', 'port': 9001},
  }, {
      'vmc': {'on': not a.no_vmc, 'host': vh, 'port': vp},
      'osc': {'on': not a.no_osc, 'host': oh, 'port': op, 'prefix': a.prefix},
      'udp': {'on': bool(a.udp), 'host': uh, 'port': up},
  })
  relay = Relay(cfg)
  clients = set()                       # connected web pages (OSC in goes to them)
  oih, oip = parse_target(a.osc_in)
  _describe = relay.describe
  relay.describe = lambda: _describe() + ([] if a.no_osc_in else [f'OSC in <- {oih}:{oip}  (controls the page; see the OSC map)'])
  stats = {'n': 0, 't': time.time()}

  def show_outputs(title):
    print(f'\n{title}')
    for line in relay.describe(): print('  ' + line)
    sys.stdout.flush()

  def config_msg():
    return ws_text_frame(json.dumps({'type': 'config', 'config': relay.cfg, 'outputs': relay.describe()}))

  async def handle(reader, writer):
    peer = writer.get_extra_info('peername')
    connected = False
    try:
      if not await ws_handshake(reader, writer, a.allow_origin):
        return
      connected = True
      clients.add(writer)
      print(f'\nweb page connected ({peer[0]})', flush=True)
      writer.write(config_msg()); await writer.drain()
      async for raw in ws_frames(reader, writer):
        try:
          frame = json.loads(raw)
        except json.JSONDecodeError:
          continue
        if not isinstance(frame, dict):
          continue
        if frame.get('type') == 'config':
          relay.cfg = merge_config(relay.cfg, frame.get('config') or {})
          show_outputs('outputs changed from the web page:')
          writer.write(config_msg()); await writer.drain()
          continue
        relay.frame(raw, frame)
        stats['n'] += 1
        now = time.time()
        if not a.quiet and now - stats['t'] > 0.5:
          rate = stats['n'] / (now - stats['t'])
          if frame.get('found') and frame.get('euler') and frame.get('names'):
            e = dict(zip(frame['names'], frame['euler']))
            hips, le, re_ = e.get('hips', [0, 0, 0]), e.get('left_elbow', [0, 0, 0]), e.get('right_elbow', [0, 0, 0])
            line = f"\r{rate:5.1f} msg/s  hips turn {hips[1]:+6.1f}  elbows L {abs(le[0]) + abs(le[1]) + abs(le[2]):5.0f} R {abs(re_[0]) + abs(re_[1]) + abs(re_[2]):5.0f}   "
          elif frame.get('found'):
            line = f"\r{rate:5.1f} msg/s  tracking" + ' ' * 40
          else:
            line = f'\r{rate:5.1f} msg/s  no person' + ' ' * 40
          sys.stdout.write(line); sys.stdout.flush()
          stats['n'], stats['t'] = 0, now
    except (asyncio.IncompleteReadError, ConnectionError, asyncio.LimitOverrunError):
      pass
    finally:
      clients.discard(writer)
      if connected:
        print('\nweb page disconnected', flush=True)
      writer.close()

  async def serve():
    server = await asyncio.start_server(handle, '127.0.0.1', a.ws_port, limit=1 << 20)
    print('GNM Body Tracker relay')
    print(f'  waiting for the web page on ws://localhost:{a.ws_port}')
    show_outputs("outputs (change them in the web page's Outputs menu):")
    print('  press Ctrl+C to stop\n', flush=True)
    async with server:
      if not a.no_osc_in:
        try:
          await asyncio.get_running_loop().create_datagram_endpoint(lambda: OscIn(clients, a.quiet), local_addr=(oih, oip))
          print(f'  OSC in: listening on {oih}:{oip}', flush=True)
        except OSError as e:
          print(f'  OSC in: could not listen on {oih}:{oip} ({e})', flush=True)
      await server.serve_forever()

  try:
    asyncio.run(serve())
  except KeyboardInterrupt:
    print('\nstopped')
  except OSError as e:
    print(f'Could not listen on port {a.ws_port}: {e}\n'
          f'Is the relay already running? Or pick another port with --ws-port.')


if __name__ == '__main__':
  main()
