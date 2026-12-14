import type { Cell, Row, Worksheet, Workbook } from 'exceljs';
import type { SystemStockReport, SystemStockValues } from './system-daily-check-bi.models';

const ink = 'FF202833';
const orange = 'FFE87524';
const red = { fill: 'FFFDE8E7', text: 'FF9F251B' };
const green = { fill: 'FFE4F3E9', text: 'FF17633D' };
const gray = { fill: 'FFE9EDF2', text: 'FF4B5563' };

function fill(cell: Cell, color: string): void {
  cell.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: color } };
}

function tone(cell: Cell, palette: { fill: string; text: string }): void {
  fill(cell, palette.fill);
  cell.font = { name: 'Calibri', size: 11, bold: true, color: { argb: palette.text } };
}

function title(sheet: Worksheet, lastColumn: number, heading: string, subtitle: string): void {
  sheet.mergeCells(1, 1, 1, lastColumn);
  sheet.mergeCells(2, 1, 2, lastColumn);
  const main = sheet.getCell(1, 1);
  main.value = heading;
  fill(main, ink);
  main.font = { name: 'Calibri', size: 19, bold: true, color: { argb: 'FFFFFFFF' } };
  main.alignment = { vertical: 'middle', indent: 1 };
  sheet.getRow(1).height = 38;
  const sub = sheet.getCell(2, 1);
  sub.value = subtitle;
  fill(sub, orange);
  sub.font = { name: 'Calibri', size: 11, bold: true, color: { argb: 'FF202833' } };
  sub.alignment = { vertical: 'middle', indent: 1 };
  sheet.getRow(2).height = 24;
}

function header(row: Row): void {
  row.height = 30;
  row.eachCell(cell => {
    fill(cell, ink);
    cell.font = { name: 'Calibri', size: 11, bold: true, color: { argb: 'FFFFFFFF' } };
    cell.alignment = { vertical: 'middle', horizontal: 'center', wrapText: true };
  });
}

function body(row: Row, count: number, striped: boolean): void {
  row.height = 23;
  for (let i = 1; i <= count; i++) {
    const cell = row.getCell(i);
    fill(cell, striped ? 'FFF2F5F8' : 'FFFFFFFF');
    cell.font = { name: 'Calibri', size: 11, color: { argb: ink } };
    cell.alignment = { vertical: 'middle', horizontal: 'center' };
    cell.border = { bottom: { style: 'thin', color: { argb: 'FFE3E8EF' } } };
  }
}

export async function buildSystemStockWorkbook(
  report: SystemStockReport,
  statusLabel: (row: SystemStockValues) => string,
  alertLabel: (row: SystemStockValues) => string,
): Promise<Workbook> {
  const excel = await import('exceljs');
  const workbook = new excel.Workbook();
  workbook.creator = 'Suite Ultra';
  workbook.company = 'Ultra Gym';
  const detail = workbook.addWorksheet('Existencias', {
    views: [{ state: 'frozen', ySplit: 4, xSplit: 2, showGridLines: false }],
    properties: { tabColor: { argb: orange } },
  });
  [14, 28, 12, 12, 17, 17, 17, 18, 22, 12].forEach((width, index) => {
    detail.getColumn(index + 1).width = width;
  });
  title(detail, 10, 'ULTRA GYM  |  EXISTENCIAS DE SISTEMAS',
    'Corte: ' + report.business_date + '  ·  Mínimo: ' + report.minimum_stock + ' por insumo');
  detail.getRow(4).values = ['Corte', 'Sucursal', 'Lectores', 'Gomas', 'Faltantes lectores',
    'Faltantes gomas', 'Faltantes totales', 'Estado', 'Alerta correo', 'Registro'];
  header(detail.getRow(4));
  report.rows.forEach((stock, index) => {
    const row = detail.addRow([
      report.business_date, stock.sucursal, stock.fingerprint_reader_stock,
      stock.keyboard_rubber_stock, stock.fingerprint_reader_missing,
      stock.keyboard_rubber_missing, stock.missing_units,
      statusLabel(stock), alertLabel(stock), stock.check_id,
    ]);
    body(row, 10, index % 2 === 1);
    row.getCell(2).alignment = { vertical: 'middle', horizontal: 'left', indent: 1 };
    row.getCell(2).font = { name: 'Calibri', size: 11, bold: true, color: { argb: ink } };
    for (const col of [3, 4]) {
      const cell = row.getCell(col);
      if (typeof cell.value === 'number') tone(cell, cell.value < report.minimum_stock ? red : green);
    }
    for (const col of [5, 6, 7]) {
      const cell = row.getCell(col);
      if (typeof cell.value === 'number' && cell.value > 0) tone(cell, red);
    }
    tone(row.getCell(8), stock.status === 'SHORTAGE' ? red : stock.status === 'SUFFICIENT' ? green : gray);
    if (stock.alert_status === 'SENT') tone(row.getCell(9), green);
    if (stock.alert_status === 'FAILED') tone(row.getCell(9), red);
  });
  detail.autoFilter = 'A4:J' + detail.rowCount;

  const summary = workbook.addWorksheet('Resumen', {
    views: [{ state: 'frozen', ySplit: 4, showGridLines: false }],
    properties: { tabColor: { argb: ink } },
  });
  summary.getColumn(1).width = 38;
  summary.getColumn(2).width = 22;
  title(summary, 2, 'ABASTECIMIENTO SEMANAL', 'ULTRA GYM  ·  SISTEMAS');
  summary.getRow(4).values = ['Indicador', 'Valor'];
  header(summary.getRow(4));
  const indicators: Array<[string, string | number | null, typeof red | null]> = [
    ['Corte', report.business_date, null],
    ['Sucursales esperadas', report.summary.expected, null],
    ['Stock suficiente', report.summary.sufficient, green],
    ['Con desabasto', report.summary.shortage, red],
    ['Sin captura', report.summary.no_capture, gray],
    ['Lectores faltantes', report.summary.fingerprint_reader_missing, null],
    ['Gomas faltantes', report.summary.keyboard_rubber_missing, null],
    ['Unidades faltantes', report.summary.missing_units, red],
    ['Mínimo por insumo', report.minimum_stock, null],
  ];
  indicators.forEach(([label, value, palette], index) => {
    const row = summary.addRow([label, value]);
    body(row, 2, index % 2 === 1);
    row.getCell(1).alignment = { vertical: 'middle', horizontal: 'left', indent: 1 };
    if (palette) {
      tone(row.getCell(1), palette);
      tone(row.getCell(2), palette);
      row.height = 29;
    }
  });
  return workbook;
}
