import csv
import time
from unittest.mock import Mock

import pytest
from openpyxl import load_workbook

from batch_summary import BatchSummary, FIELDS, batch_result
from test_batch import gui  # noqa: F401
from test_records import put
import cycle_v1_4 as m


def read_summary(path):
    wb = load_workbook(path)
    try:
        ws = wb.active
        return {row[0]: row[1:] for row in ws.values if row[0] is not None}
    finally:
        wb.close()


def setup_ports(app, selected, loops=2):
    app.send_cmd_sync = Mock(side_effect=lambda cmd: 'ACK:' + cmd)
    app.ping_host = Mock(return_value=True)
    app.get_mac_address = Mock(return_value='00-E0-4C-86-70-01')
    app.responsive_sleep = Mock(return_value=True)
    for p, u in enumerate(app.ui_ports):
        u['var_enable'].set(p in selected)
        for key, value in [('entry_loops', str(loops)), ('entry_on_t', '0'), ('entry_off_t', '0'), ('entry_name', 'GRG-4361')]:
            put(u[key], value)


def wait_done(app):
    deadline = time.monotonic() + 10
    while any(app.port_running) and time.monotonic() < deadline:
        app.root.update()
        time.sleep(.01)
    assert not any(app.port_running)
    assert not app.batch_ports


def csv_metadata(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.reader(stream))
    assert tuple(r[0] for r in rows[:19]) == FIELDS
    return dict(rows[:19])


@pytest.mark.parametrize('values,expected', [(['PASS'], 'PASS'), (['PASS', 'PASS'], 'PASS'),
    (['PASS', 'FAIL'], 'FAIL'), (['TESTING', 'FAIL'], 'FAIL'), (['PASS', 'TESTING'], 'TESTING'),
    (['PASS', 'ABORTED'], 'ABORTED'), (['ERROR', 'ABORTED'], 'ERROR'), ([], 'ERROR'),
    (['ERROR', 'TESTING'], 'TESTING')])
def test_batch_result(values, expected):
    assert batch_result(values) == expected


@pytest.mark.parametrize('selected', [[0], [0, 3, 6], list(range(8))])
def test_summary_matches_csv(gui, selected):
    setup_ports(gui, selected)
    gui.toggle_all_tests()
    path = next(gui.record_dir.glob('Summary_*.xlsx'))
    before = read_summary(path)
    assert before['Batch Result'][0] == 'TESTING'
    assert list(before['Test Item']) == [f'PB{p}' for p in selected]
    wait_done(gui)
    summary = read_summary(path)
    assert summary['Batch Result'][0] == 'PASS'
    assert len(list(gui.record_dir.glob('Report_*.csv'))) == len(selected)
    for col, p in enumerate(selected):
        data = csv_metadata(next(gui.record_dir.glob(f'Report_PB{p}_*.csv')))
        for field, value in data.items():
            if field == 'Port':
                assert summary['Test Item'][col] == value
                continue
            index = 0 if field in ('Version', 'PO No.', 'Model name', 'Fast Mode') else col
            x = summary[field][index]
            if field in ('ON time (s)', 'OFF time (s)'):
                assert float(x) == float(value)
            else:
                assert str(x if x is not None else '') == value
    assert len(summary) == 21  # 19 source fields (Port as header), title and batch result
    wb = load_workbook(path)
    try:
        ws = wb.active
        assert ws.page_setup.orientation == 'landscape'
        assert ws.freeze_panes is not None
        assert ws['B2'].fill.fgColor.rgb.endswith('C6EFCE')
    finally:
        wb.close()


def test_mixed_fields(gui):
    setup_ports(gui, [0, 3])
    put(gui.ui_ports[3]['entry_name'], '=1+1')
    gui.ui_ports[3]['var_fast'].set(True)
    gui.toggle_all_tests()
    wait_done(gui)
    path = next(gui.record_dir.glob('Summary_*.xlsx'))
    data = read_summary(path)
    assert data['Model name'] == ('GRG-4361', '=1+1')
    assert data['Fast Mode'] == ('no', 'yes')
    wb = load_workbook(path)
    try:
        for row in wb.active:
            for cell in row:
                assert cell.data_type != 'f'
    finally:
        wb.close()


def test_individual_start_no_summary(gui):
    setup_ports(gui, [0])
    gui.toggle_port_test(0)
    wait_done(gui)
    assert not list(gui.record_dir.glob('Summary_*.xlsx'))
    assert len(list(gui.record_dir.glob('Report_*.csv'))) == 1


def test_retest_no_overwrite(gui):
    setup_ports(gui, [0, 3])
    gui.toggle_all_tests()
    wait_done(gui)
    first = next(gui.record_dir.glob('Summary_*.xlsx'))
    old = first.read_bytes()
    gui.toggle_all_tests()
    wait_done(gui)
    assert len(list(gui.record_dir.glob('Summary_*.xlsx'))) == 2
    assert first.read_bytes() == old
    assert len(list(gui.record_dir.glob('Report_*.csv'))) == 4
    put(gui.entry_po, 'PO-SECOND')
    gui.toggle_all_tests()
    wait_done(gui)
    assert len(list(gui.record_dir.glob('Summary_*.xlsx'))) == 1
    assert read_summary(next(gui.record_dir.glob('Summary_*.xlsx')))['PO No.'][0] == 'PO-SECOND'


def test_stop_all_updates_summary(gui):
    import threading
    setup_ports(gui, [0, 3, 6])
    gate = threading.Event()
    def wait(p, *args):
        gate.wait(5)
        return not gui.port_stop_requested[p]
    gui.responsive_sleep = wait
    gui.toggle_all_tests()
    gui.toggle_all_tests()
    gate.set()
    wait_done(gui)
    result = read_summary(next(gui.record_dir.glob('Summary_*.xlsx')))
    assert result['Batch Result'][0] == 'ABORTED'
    assert result['Overall Result'] == ('ABORTED',)*3
    assert result['Evaluated cycles'] == (0,)*3


def test_fail_threshold_summary(gui):
    setup_ports(gui, [0, 3], 7)
    gui.ping_host = Mock(side_effect=lambda ip: ip.endswith('.100'))
    gui.toggle_all_tests()
    wait_done(gui)
    data = read_summary(next(gui.record_dir.glob('Summary_*.xlsx')))
    assert data['Batch Result'][0] == 'FAIL'
    assert data['Overall Result'] == ('PASS', 'FAIL')
    assert data['FAIL'] == (0, 7)


def test_partial_completion_and_individual_restart(gui):
    import threading
    setup_ports(gui, [0, 3])
    gate = threading.Event()
    def wait(p, *args):
        if p == 3:
            gate.wait(5)
        return True
    gui.responsive_sleep = wait
    gui.toggle_all_tests()
    path = next(gui.record_dir.glob('Summary_*.xlsx'))
    deadline = time.monotonic() + 3
    while gui.port_running[0] and time.monotonic() < deadline:
        gui.root.update()
        time.sleep(.01)
    assert not gui.port_running[0] and gui.port_running[3]
    data = read_summary(path)
    assert data['Overall Result'] == ('PASS', 'TESTING')
    put(gui.ui_ports[0]['entry_name'], 'RETEST')
    gui.toggle_port_test(0)
    gate.set()
    wait_done(gui)
    data = read_summary(path)
    assert data['Model name'][0] == 'GRG-4361'
    assert data['Overall Result'] == ('PASS', 'PASS')
    assert len(list(gui.record_dir.glob('Report_*.csv'))) == 3


def test_start_failure(gui):
    setup_ports(gui, [0, 3, 6])
    gui.start_port = Mock(side_effect=RuntimeError('thread start failed'))
    gui.toggle_all_tests()
    result = read_summary(next(gui.record_dir.glob('Summary_*.xlsx')))
    assert result['Batch Result'][0] == 'ERROR'
    assert result['Overall Result'] == ('ERROR',)*3
    assert not gui.batch_ports


def test_initial_write_failure_blocks_start(gui, monkeypatch):
    setup_ports(gui, [0])
    gui.start_port = Mock()
    monkeypatch.setattr(BatchSummary, 'save', Mock(side_effect=OSError('disk full')))
    gui.toggle_all_tests()
    gui.start_port.assert_not_called()
    assert not gui.batch_ports
    m.messagebox.showerror.assert_called_once()


def test_csv_write_failure_not_pass(gui, monkeypatch):
    setup_ports(gui, [0])
    original_open = open
    def fail_csv(path, *args, **kwargs):
        if str(path).endswith('.csv'):
            raise OSError('disk full')
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(m, 'open', fail_csv, raising=False)
    gui.toggle_all_tests()
    wait_done(gui)
    data = read_summary(next(gui.record_dir.glob('Summary_*.xlsx')))
    assert data['Batch Result'][0] == 'ERROR'
    assert 'CSV export failed' in data['Error'][0]


def test_locked_summary_recovery(gui, monkeypatch):
    import batch_summary
    setup_ports(gui, [0])
    original = batch_summary.os.replace
    first_path = []
    def simulate_lock(src, dst):
        if not first_path:
            first_path.append(dst)
        elif dst == first_path[0]:
            raise PermissionError('Excel has file open')
        return original(src, dst)
    monkeypatch.setattr(batch_summary.os, 'replace', simulate_lock)
    gui.toggle_all_tests()
    wait_done(gui)
    recovery = next(gui.record_dir.glob('Summary_*_recovery_*.xlsx'))
    assert read_summary(recovery)['Batch Result'][0] == 'PASS'
    assert read_summary(first_path[0])['Batch Result'][0] == 'TESTING'


def test_packaged_smoke_source(tmp_path):
    from batch_summary import packaged_smoke
    path = packaged_smoke(tmp_path)
    assert read_summary(path)['Batch Result'][0] == 'PASS'
