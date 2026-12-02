import csv
from unittest.mock import Mock

import pytest

from record_rules import copy_value, sequential_ips, validate_po
from test_batch import gui  # noqa: F401
from test_regression import fixture, read_report, run


@pytest.mark.parametrize('raw,expected', [('192.168.1.1', '192.168.1.8'), ('192.168.2.247', '192.168.2.254'), ('10.0.0.121', '10.0.0.128')])
def test_ip_range(raw, expected):
    values = sequential_ips(raw)
    assert len(set(values)) == 8
    assert values[0] == raw and values[-1] == expected


@pytest.mark.parametrize('raw', ['192.168.1.248', '192.168.1.0', '192.168.1.255', 'bad', '::1', '224.1.1.1', '127.0.0.1'])
def test_invalid_range(raw):
    with pytest.raises(ValueError):
        sequential_ips(raw)


@pytest.mark.parametrize('raw', ['', '..', '../other', 'a/b', 'a\\b', 'C:bad', 'CON', 'LPT1.txt', 'NUL', 'abc.', 'x'*65, 'a?b'])
def test_invalid_po(raw):
    with pytest.raises(ValueError):
        validate_po(raw)


@pytest.mark.parametrize('raw', ['14045678-1', 'PO_123', ' ABC.1 '])
def test_valid_po(raw):
    assert validate_po(raw) == raw.strip()


@pytest.mark.parametrize('key,raw', [('entry_name', ''), ('entry_loops', '0'), ('entry_loops', '1.5'), ('entry_off_t', '-1'), ('entry_on_t', 'nan'), ('entry_on_t', 'inf')])
def test_invalid_copy(key, raw):
    with pytest.raises(ValueError):
        copy_value(key, raw)


def put(entry, value):
    entry.delete(0, 'end')
    entry.insert(0, value)


@pytest.mark.parametrize('key,value', [('entry_name', 'GRG-4361u'), ('entry_off_t', '5'), ('entry_on_t', '70'), ('entry_loops', '3')])
def test_gui_copy(gui, key, value):
    put(gui.ui_ports[0][key], value)
    gui.batch_buttons[key].invoke()
    assert all(u[key].get() == value for u in gui.ui_ports)


def test_gui_copy_ip(gui):
    put(gui.ui_ports[0]['entry_ip'], '192.168.1.1')
    gui.batch_buttons['entry_ip'].invoke()
    assert [u['entry_ip'].get() for u in gui.ui_ports] == sequential_ips('192.168.1.1')
    put(gui.ui_ports[0]['entry_ip'], '192.168.1.248')
    before = [u['entry_ip'].get() for u in gui.ui_ports]
    gui.batch_buttons['entry_ip'].invoke()
    assert [u['entry_ip'].get() for u in gui.ui_ports] == before


def test_copy_on_time_preserves_fast(gui):
    put(gui.ui_ports[0]['entry_on_t'], '70')
    gui.ui_ports[1]['var_fast'].set(True)
    gui.toggle_fast_test_ui(1)
    gui.batch_buttons['entry_on_t'].invoke()
    assert gui.ui_ports[1]['entry_on_t'].get() == '70'
    assert str(gui.ui_ports[1]['entry_on_t'].cget('state')) == 'disabled'


def test_po_required(gui):
    put(gui.entry_po, '')
    gui.start_port = Mock()
    gui.toggle_all_tests()
    gui.toggle_port_test(0)
    gui.start_port.assert_not_called()


def test_po_switch_and_lock(gui):
    assert gui.prepare_po()
    first = gui.record_dir
    assert first.name == 'PO-TEST'
    gui.log('Ping test marker')
    assert list(first.glob('Execution_*.log')) and list(first.glob('Debug_*.log'))
    gui.port_running[0] = True
    gui.update_stop_all_btn_state()
    assert str(gui.entry_po.cget('state')) == 'readonly'
    assert all(str(gui.batch_buttons[k].cget('state')) == 'disabled' for k in ('entry_ip','entry_name','entry_off_t','entry_on_t','entry_loops'))
    gui.entry_po.config(state='normal')
    put(gui.entry_po, 'PO-NEW')
    assert not gui.prepare_po() and gui.record_dir == first
    gui.port_running[0] = False
    gui.update_stop_all_btn_state()
    assert gui.prepare_po()
    assert gui.record_dir.name == 'PO-NEW'
    assert list(first.glob('Execution_*.log'))


@pytest.mark.parametrize('mac,token', [('00-E0-4C-86-70-01', '00E04C867001'), ('UNKNOWN', 'UNKNOWN_MAC'), ('bad', 'UNKNOWN_MAC')])
def test_mac_filename(tmp_path, mac, token):
    app = fixture(tmp_path, [True]*8)
    app.active_po = 'PO-123'
    app.get_mac_address.return_value = mac
    paths = run(app)
    assert token in paths[0].name
    meta, _ = read_report(paths[0])
    assert meta['PO No.'] == 'PO-123'
    assert len(run(app)) == 2


def test_cycle_po_report(tmp_path):
    app = fixture(tmp_path, [])
    app.active_po = 'PO-CYCLE'
    config = {'sequence':[0,1], 'mode':'OFF_FIRST', 'ms_interval':0, 'dwell_time':0, 'ping_enabled':False}
    app.generate_cycle_csv_report(config, '2026-12-02 10:00:00', '2026-12-02 10:00:01', [])
    with next(tmp_path.glob('Report_CycleMode*.csv')).open(encoding='utf-8-sig', newline='') as f:
        assert ['PO No.', 'PO-CYCLE'] in list(csv.reader(f))
