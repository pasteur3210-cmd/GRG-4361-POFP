import csv
import itertools
import sys
import types
from pathlib import Path
from unittest.mock import Mock
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Simulation fallback only; CI installs actual pyserial.
try:
    import serial  # noqa: F401
except ImportError:
    serial = types.ModuleType('serial')
    serial.tools = types.ModuleType('serial.tools')
    serial.tools.list_ports = types.ModuleType('serial.tools.list_ports')
    def empty_comports():
        return []
    serial.tools.list_ports.comports = empty_comports
    sys.modules.update({'serial': serial, 'serial.tools': serial.tools,
                        'serial.tools.list_ports': serial.tools.list_ports})
from cycle_v1_4 import PowerJigApp
from cycle_rules import overall_result


def fixture(tmp_path, samples):
    app = PowerJigApp.__new__(PowerJigApp)
    app.ui_ports = [{k: Mock() for k in ('entry_ip','lbl_mac','lbl_ok','lbl_fail','lbl_counter','lbl_duration','lbl_port')} for _ in range(8)]
    app.port_stop_requested = [False]*8
    app.record_dir = tmp_path
    app.send_cmd_sync = Mock(side_effect=lambda cmd: 'ACK:'+cmd)
    app.ping_host = Mock(side_effect=samples)
    app.responsive_sleep = Mock(return_value=True)
    app.get_mac_address = Mock(return_value='00-E0-4C-86-70-01')
    app.log = Mock()
    app.finish_port_test = Mock()
    app.set_port_label_color = Mock()
    app.set_result_color = Mock(wraps=app.set_result_color)
    return app


def run(app, loops=1, fail_stop=False, fast=False, port=0):
    app.run_single_port_test(port, ('DUT', '192.168.1.1', 0, 0, loops, fast, fail_stop))
    return list(app.record_dir.glob('Report_*.csv'))


def read_report(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.reader(stream))
    split = rows.index([])
    return dict(rows[:split]), list(csv.DictReader([','.join(r) for r in rows[split+1:]]))


@pytest.mark.parametrize('samples', list(itertools.product([False, True], repeat=4)))
def test_all_packet_patterns(tmp_path, samples):
    app = fixture(tmp_path, samples)
    meta, rows = read_report(run(app)[0])
    assert app.ping_host.call_count == 4
    assert rows[0]['Ping Info (OK/Lost)'] == f'{sum(samples)} / {4-sum(samples)}'
    assert rows[0]['Packet States'] == ' '.join('OK' if x else 'LOST' for x in samples)
    assert rows[0]['Cycle Result'] == ('PASS' if any(samples) else 'FAIL')
    assert meta['Overall Result'] == 'PASS'  # <=5 failures and completed
    assert [c.args[0] for c in app.send_cmd_sync.call_args_list] == ['SET:PB0:1','SET:PB0:0']


@pytest.mark.parametrize('fails', [0,1,4,5,6,7,10])
@pytest.mark.parametrize('fail_stop', [False,True])
def test_boundary_and_fail_stop(tmp_path, fails, fail_stop):
    app = fixture(tmp_path, [False]*4*fails + [True]*4*(10-fails))
    meta, rows = read_report(run(app, 10, fail_stop)[0])
    assert meta['Overall Result'] == ('FAIL' if fails>5 else 'PASS')
    stopped = fail_stop and fails>5
    assert len(rows) == (6 if stopped else 10)
    assert app.send_cmd_sync.call_args.args[0] == ('SET:PB0:1' if stopped else 'SET:PB0:0')
    if fails>5:
        assert any(c.args[1]=='FAIL' for c in app.set_result_color.call_args_list)
    assert app.set_result_color.call_args.args[1] == meta['Overall Result']


def test_stop_mid_round(tmp_path):
    app = fixture(tmp_path, [])
    def stop(_):
        app.port_stop_requested[0] = True
        return True
    app.ping_host.side_effect = stop
    meta, rows = read_report(run(app, 3)[0])
    assert meta['Overall Result']=='ABORTED' and not rows
    assert app.send_cmd_sync.call_args.args[0]=='SET:PB0:0'


def test_ack_error(tmp_path):
    app = fixture(tmp_path, [True]*4)
    def ack_or_empty(cmd):
        return '' if cmd.endswith(':1') else 'ACK:'+cmd
    app.send_cmd_sync.side_effect = ack_or_empty
    meta, rows = read_report(run(app)[0])
    assert meta['Overall Result']=='ERROR' and not rows
    assert app.ping_host.call_count == 0


def test_ping_exception(tmp_path):
    app = fixture(tmp_path, [])
    app.ping_host.side_effect = OSError('missing ping')
    meta, _ = read_report(run(app)[0])
    assert meta['Overall Result']=='ERROR'
    assert app.send_cmd_sync.call_args.args[0]=='SET:PB0:0'


def test_fast_preserved(tmp_path):
    app = fixture(tmp_path, [True,True,False,True,True,True])
    meta, rows = read_report(run(app, fast=True)[0])
    assert rows[0]['Ping Info (OK/Lost)']=='5 / 1'
    assert meta['Overall Result']=='PASS'


@pytest.mark.parametrize('port', range(8))
def test_port_mapping(tmp_path, port):
    app = fixture(tmp_path, [True]*4)
    meta, _ = read_report(run(app, port=port)[0])
    assert meta['Port']==f'PB{port}'
    assert [c.args[0] for c in app.send_cmd_sync.call_args_list]==[f'SET:PB{port}:1',f'SET:PB{port}:0']


def test_no_overwrite(tmp_path):
    app = fixture(tmp_path, [True]*8)
    run(app)
    assert len(run(app))==2


@pytest.mark.parametrize('fails,done,error,expected', [(5,True,False,'PASS'),(6,False,False,'FAIL'),(0,False,False,'TESTING'),(0,True,True,'ERROR'),(6,True,True,'FAIL')])
def test_overall(fails,done,error,expected):
    assert overall_result(fails,done,error)==expected


@pytest.mark.parametrize('out,code,expected', [(b'Reply from 192.168.1.1: bytes=32 time<1ms TTL=64',0,True),(b'Destination host unreachable.',0,False),(b'Request timed out.',1,False),(b'64 bytes from 192.168.1.1: ttl=64 time=1 ms',0,True)])
def test_ping_parser(monkeypatch,out,code,expected):
    import cycle_v1_4 as m
    app=PowerJigApp.__new__(PowerJigApp)
    app.log=Mock()
    monkeypatch.setattr(m.platform,'system',lambda:'Linux')
    monkeypatch.setattr(m.subprocess,'run',lambda *a,**kw: types.SimpleNamespace(stdout=out,returncode=code))
    assert app.ping_host('192.168.1.1') is expected


def test_long_run_1000(tmp_path):
    app = fixture(tmp_path, [True,False,False,False]*1000)
    meta, rows = read_report(run(app, 1000)[0])
    assert len(rows)==1000 and meta['PASS']=='1000' and meta['FAIL']=='0'
    assert app.ping_host.call_count==4000 and app.send_cmd_sync.call_count==2000


@pytest.mark.parametrize('mode,expected', [('OFF_FIRST',['SET:PB0:1','SET:PB0:0','SET:PB1:1','SET:PB1:0','SET:PB0:1']),('ON_FIRST',['SET:PB0:1','SET:PB1:1','SET:PB0:0','SET:PB0:1','SET:PB1:0'])])
def test_sequential_legacy(tmp_path,mode,expected):
    app=fixture(tmp_path, [])
    app.cycle_running=True
    app.set_cycle_chk_color=Mock()
    for name in ('lbl_cycle_progress','lbl_cycle_pass','lbl_cycle_fail','btn_cycle_start','btn_cycle_stop'):
        setattr(app,name,Mock())
    config={'sequence':[0,1],'ms_interval':0,'dwell_time':0,'mode':mode,'total_loops':1,'ping_enabled':False,'ip':'','delay_ping':0}
    app.run_cycle_mode_thread(config)
    assert [c.args[0] for c in app.send_cmd_sync.call_args_list]==expected
    assert not app.cycle_running
    assert len(list(tmp_path.glob('Report_CycleMode*.csv')))==1


def test_english_ui_source():
    import re
    source=Path(__file__).resolve().parents[1]/'cycle_v1_4.py'
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith('#'):
            continue
        assert not re.search('[\u4e00-\u9fff]',line.split('#',1)[0])


def test_nonconsecutive_failures_retained(tmp_path):
    app=fixture(tmp_path, ([False]*4+[True]*4)*6)
    meta, rows=read_report(run(app,12)[0])
    assert meta['Overall Result']=='FAIL'
    assert rows[-1]['Accumulated Fail']=='6' and rows[-1]['Cycle Result']=='PASS'
    assert app.set_result_color.call_args.args[1]=='FAIL'


def test_stop_during_off_not_green(tmp_path):
    app=fixture(tmp_path, [True]*4)
    app.responsive_sleep.side_effect=[True,False]
    meta, rows=read_report(run(app)[0])
    assert meta['Overall Result']=='ABORTED' and rows[0]['Cycle Completed']=='False'


def test_english_ui_source_with_cp1252_default(monkeypatch):
    """Simulate Windows ANSI default even on a UTF-8 host."""
    original = Path.read_text
    source = Path(__file__).resolve().parents[1] / 'cycle_v1_4.py'
    with pytest.raises(UnicodeDecodeError):
        original(source, encoding='cp1252')

    def windows_read_text(self, encoding=None, errors=None):
        return original(self, encoding=encoding or 'cp1252', errors=errors)

    monkeypatch.setattr(Path, 'read_text', windows_read_text)
    test_english_ui_source()
