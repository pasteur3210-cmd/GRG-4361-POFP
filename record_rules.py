"""Pure batch parameter and Windows-safe record naming rules."""
import ipaddress
import math
import re


def sequential_ips(raw):
    ip = ipaddress.IPv4Address(raw.strip())
    last = int(str(ip).split('.')[-1])
    if not 1 <= last <= 247 or ip.is_multicast or ip.is_unspecified or ip.is_loopback or ip.is_reserved:
        raise ValueError('PB0 must allow eight host addresses in the same /24 range.')
    return [str(ip + i) for i in range(8)]


def validate_po(raw):
    po = raw.strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', po) or po.endswith('.'):
        raise ValueError('Enter a valid PO (letters, digits, dash, underscore or dot).')
    if re.fullmatch(r'CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]', po.split('.')[0], re.I):
        raise ValueError('Reserved Windows directory name.')
    return po


def copy_value(key, raw):
    value = raw.strip()
    if key == 'entry_name':
        if not value:
            raise ValueError('DUT Name is required.')
    elif key == 'entry_loops':
        if int(value) <= 0:
            raise ValueError('Cycles must be positive.')
    elif key in ('entry_off_t', 'entry_on_t'):
        number = float(value)
        if not math.isfinite(number) or number < 0:
            raise ValueError('Duration must be finite and nonnegative.')
    else:
        raise ValueError('Unsupported parameter.')
    return value


def report_path(folder, prefix, start):
    stamp = re.sub(r'[^0-9]', '', start)
    stem = f'{prefix}_{stamp[:8]}_{stamp[8:]}'
    path = folder / f'{stem}.csv'
    index = 2
    while path.exists():
        path = folder / f'{stem}_{index:03d}.csv'
        index += 1
    return path
