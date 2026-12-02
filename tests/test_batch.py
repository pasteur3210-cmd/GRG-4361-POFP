import types
import time
from unittest.mock import Mock
import pytest
from test_regression import PowerJigApp
import cycle_v1_4 as m

@pytest.fixture
def gui(tmp_path, monkeypatch, tk_session):
    root = m.tk.Toplevel(tk_session)
    root.withdraw()
    app = None
    existing = set(root.tk.splitlist(root.tk.call('after', 'info')))
    try:
        monkeypatch.setattr(m.serial.tools.list_ports, 'comports', lambda: [])
        monkeypatch.setattr(m.messagebox, 'showerror', Mock())
        monkeypatch.setattr(m.messagebox, 'showwarning', Mock())
        monkeypatch.setattr(m.messagebox, 'askyesno', Mock(return_value=True))
        app = PowerJigApp(root)
        app.record_dir = tmp_path
        app.record_root = tmp_path
        app.entry_po.insert(0, "PO-TEST")
        app.serial_port = types.SimpleNamespace(is_open=True)
        app.set_global_btn_state('normal')
        yield app
    finally:
        if app is not None:
            app.port_stop_requested[:] = [True] * 8
            for worker in app.port_threads:
                if worker is not None:
                    worker.join(timeout=6)
                    assert not worker.is_alive(), 'GUI worker did not terminate'
        for callback in set(root.tk.splitlist(root.tk.call('after', 'info'))) - existing:
            root.after_cancel(callback)
        root.destroy()


@pytest.mark.parametrize('key,initial', [('var_enable',True),('var_fast',False),('var_failstop',False)])
def test_batch_toggle(gui,key,initial):
    assert all(u[key].get()==initial for u in gui.ui_ports)
    gui.batch_buttons[key].invoke()
    assert all(u[key].get()!=initial for u in gui.ui_ports)
    gui.batch_buttons[key].invoke()
    assert all(u[key].get()==initial for u in gui.ui_ports)
    gui.ui_ports[0][key].set(not initial)
    gui.batch_buttons[key].invoke()
    assert all(u[key].get() for u in gui.ui_ports)
    if key=='var_fast':
        assert all(str(u['entry_on_t'].cget('state'))=='disabled' for u in gui.ui_ports)
        gui.batch_buttons[key].invoke()
        assert all(str(u['entry_on_t'].cget('state'))=='normal' for u in gui.ui_ports)

@pytest.mark.parametrize('selected', [[],[0],[0,3,7],list(range(8))])
def test_start_selection(gui,selected):
    for p,u in enumerate(gui.ui_ports):
        u['var_enable'].set(p in selected)
    gui.start_port=Mock()
    gui.batch_buttons['control'].invoke()
    assert [c.args[0] for c in gui.start_port.call_args_list]==selected

@pytest.mark.parametrize('bad', ['invalid','192.168.1.100'])
def test_batch_preflight(gui,bad):
    gui.ui_ports[7]['entry_ip'].delete(0,'end')
    gui.ui_ports[7]['entry_ip'].insert(0,bad)
    gui.start_port=Mock()
    gui.batch_buttons['control'].invoke()
    gui.start_port.assert_not_called()
    m.messagebox.showerror.assert_called_once()

def test_interlocks(gui):
    gui.port_running[0]=True
    gui.update_stop_all_btn_state()
    assert str(gui.batch_buttons['control'].cget('text'))=='Stop ALL'
    assert all(str(gui.batch_buttons[k].cget('state'))=='disabled' for k in ('var_enable','var_fast','var_failstop'))
    gui.batch_buttons['control'].invoke()
    assert gui.port_stop_requested[0] and not any(gui.port_stop_requested[1:])
    gui.finish_port_test(0)
    assert str(gui.batch_buttons['control'].cget('text'))=='Start ALL'
    gui.var_cycle_enable.set(True)
    gui.toggle_cycle_mode_ui()
    assert str(gui.batch_buttons['control'].cget('state'))=='disabled'
    gui.var_cycle_enable.set(False)
    gui.toggle_cycle_mode_ui()
    assert str(gui.batch_buttons['control'].cget('state'))=='normal'
    gui.serial_port.is_open=False
    gui.set_global_btn_state('disabled')
    assert str(gui.batch_buttons['control'].cget('state'))=='disabled'

def test_eight_real_workers(gui):
    gui.send_cmd_sync=Mock(side_effect=lambda cmd:'ACK:'+cmd)
    gui.ping_host=Mock(return_value=True)
    gui.get_mac_address=Mock(return_value='00-E0-4C-86-70-01')
    gui.responsive_sleep=Mock(return_value=True)
    for u in gui.ui_ports:
        for key,value in [('entry_loops','3'),('entry_off_t','0'),('entry_on_t','0')]:
            u[key].delete(0,'end')
            u[key].insert(0,value)
    gui.batch_buttons['control'].invoke()
    deadline=time.monotonic()+10
    while any(gui.port_running) and time.monotonic()<deadline:
        gui.root.update()
        time.sleep(.01)
    assert not any(gui.port_running)
    assert gui.ping_host.call_count==96
    assert gui.send_cmd_sync.call_count==48
    assert len(list(gui.record_dir.glob('Report_*.csv')))==8
    assert str(gui.batch_buttons['control'].cget('text'))=='Start ALL'
    assert all(u['entry_ip'].cget('background')=='#16a34a' for u in gui.ui_ports)

def test_eight_workers_stop(gui):
    import threading
    gate=threading.Event()
    gui.send_cmd_sync=Mock(side_effect=lambda cmd:'ACK:'+cmd)
    gui.ping_host=Mock(return_value=True)
    gui.get_mac_address=Mock(return_value='00-E0-4C-86-70-01')
    def wait(p,*args):
        gate.wait(5)
        return not gui.port_stop_requested[p]
    gui.responsive_sleep=wait
    gui.batch_buttons['control'].invoke()
    assert all(gui.port_running)
    gui.batch_buttons['control'].invoke()
    assert all(gui.port_stop_requested)
    gate.set()
    deadline=time.monotonic()+10
    while any(gui.port_running) and time.monotonic()<deadline:
        gui.root.update()
        time.sleep(.01)
    assert not any(gui.port_running)
    assert len(list(gui.record_dir.glob('Report_*.csv')))==8
    assert all(u['entry_ip'].cget('background')=='#fde047' for u in gui.ui_ports)
    assert str(gui.batch_buttons['control'].cget('text'))=='Start ALL'
    for p in range(8):
        assert any(c.args[0]==f'SET:PB{p}:0' for c in gui.send_cmd_sync.call_args_list)
