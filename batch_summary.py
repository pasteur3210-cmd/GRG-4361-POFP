"""One workbook per Start ALL invocation; updated on the GUI thread."""
import os
import tempfile
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

VERSION = 'V1.6'
FIELDS = ('Version', 'PO No.', 'Port', 'Model name', 'Fast Mode', 'IP', 'MAC',
          'ON time (s)', 'OFF time (s)', 'Target cycles', 'Evaluated cycles',
          'Completed cycles', 'PASS', 'FAIL', 'Overall Result', 'Error',
          'Fail-Stop held ON', 'Start time', 'Stop time')
COLORS = {'PASS': 'C6EFCE', 'FAIL': 'FFC7CE', 'ABORTED': 'FFEB9C',
          'ERROR': 'FFEB9C', 'TESTING': 'DDEBF7'}


def batch_result(values):
    results = set(values)
    for status in ('FAIL', 'TESTING', 'ERROR', 'ABORTED'):
        if status in results:
            return status
    return 'PASS' if results == {'PASS'} else 'ERROR'


class BatchSummary:
    def __init__(self, folder, po, configs):
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.path = Path(folder) / f'Summary_{po}_{stamp}.xlsx'
        self.data = {}
        for port, config in configs:
            name, ip, off, on, cycles, fast, _ = config
            self.data[port] = dict(zip(FIELDS, (
                VERSION, po, f'PB{port}', name, 'yes' if fast else 'no', ip,
                '', on, off, cycles, 0, 0, 0, 0, 'TESTING', '', False, '', '')))
        self.pending = set(self.data)

    def complete(self, port, rows, report_error=''):
        if port not in self.pending:
            return
        data = dict(rows)
        if tuple(data) != FIELDS:
            raise ValueError('Unexpected independent report metadata fields')
        if report_error:
            data['Error'] = ' | '.join(filter(None, (data['Error'], report_error)))
            if data['Overall Result'] != 'FAIL':
                data['Overall Result'] = 'ERROR'
        self.data[port] = data
        self.pending.remove(port)

    def not_started(self, port, error):
        if port in self.pending:
            self.data[port]['Overall Result'] = 'ERROR'
            self.data[port]['Error'] = error
            self.pending.remove(port)

    def save(self):
        wb = Workbook()
        ws = wb.active
        ws.title = 'Batch Summary'
        ports = sorted(self.data)
        end = len(ports) + 1
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=end)
        ws['A1'] = 'POWER CYCLE TEST - BATCH SUMMARY'
        ws['A1'].font = Font(name='Calibri', size=15, bold=True, color='FFFFFF')
        ws['A1'].fill = PatternFill('solid', fgColor='24476B')
        ws.row_dimensions[1].height = 28
        status = batch_result(d['Overall Result'] for d in self.data.values())
        ws['A2'] = 'Batch Result'
        ws.merge_cells(start_row=2, start_column=2, end_row=2, end_column=end)
        ws['B2'] = status
        ws['B2'].fill = PatternFill('solid', fgColor=COLORS[status])
        ws['B2'].font = Font(bold=True)
        common = ['Version', 'PO No.']
        common += [f for f in ('Model name', 'Fast Mode')
                   if len({d[f] for d in self.data.values()}) == 1]
        row = 3
        for field in common:
            ws.cell(row, 1, field)
            ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=end)
            self.write_value(ws.cell(row, 2), self.data[ports[0]][field])
            row += 1
        ws.cell(row, 1, 'Test Item')
        for col, port in enumerate(ports, 2):
            ws.cell(row, col, f'PB{port}')
        for cell in ws[row]:
            cell.fill = PatternFill('solid', fgColor='4472C4')
            cell.font = Font(bold=True, color='FFFFFF')
        ws.freeze_panes = f'B{row + 1}'
        edge = Side(style='thin', color='D9E2F3')
        for field in FIELDS:
            if field in common or field == 'Port':
                continue
            row += 1
            ws.cell(row, 1, field).fill = PatternFill('solid', fgColor='EEF3F8')
            for col, port in enumerate(ports, 2):
                value = self.data[port][field]
                cell = ws.cell(row, col)
                self.write_value(cell, value)
                if field == 'Overall Result':
                    cell.fill = PatternFill('solid', fgColor=COLORS.get(value, 'FFEB9C'))
                    cell.font = Font(bold=True)
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            for cell in ws[row]:
                cell.border = Border(bottom=edge)
            if field == 'Error':
                ws.row_dimensions[row].height = 42 if any(self.data[p][field] for p in ports) else 18
        ws.column_dimensions['A'].width = 25
        for col in range(2, end + 1):
            ws.column_dimensions[get_column_letter(col)].width = 24
        ws.sheet_view.showGridLines = False
        ws.print_options.horizontalCentered = True
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 1
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_margins = PageMargins(left=.25, right=.25, top=.35, bottom=.35)
        ws.print_area = f'A1:{get_column_letter(end)}{row}'
        # Save atomically so a partial workbook cannot replace a valid snapshot.
        with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix='.xlsx', delete=False) as tmp:
            temp = Path(tmp.name)
        try:
            wb.save(temp)
            os.replace(temp, self.path)
        finally:
            wb.close()
            temp.unlink(missing_ok=True)

    @staticmethod
    def write_value(cell, value):
        cell.value = value
        if isinstance(value, str):
            # DUT names and error messages must be literal, never Excel formulas.
            cell.data_type = 's'


def packaged_smoke(folder):
    """Exercise XLSX generation without opening GUI or connecting hardware."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    batch = BatchSummary(folder, 'SMOKE', [(0, ('DUT', '192.168.1.1', 5, 70, 1, False, False))])
    row = batch.data[0].copy()
    row.update({'Overall Result': 'PASS', 'PASS': 1, 'Evaluated cycles': 1,
                'Completed cycles': 1, 'MAC': '00-E0-4C-86-70-01'})
    batch.complete(0, list(row.items()))
    batch.save()
    return batch.path
